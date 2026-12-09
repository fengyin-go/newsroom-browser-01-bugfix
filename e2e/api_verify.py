"""批量分析改造的 API 级验证（隔离运行，只读本机测试后端）。

场景一：64 条批次答复晚到 800ms 期间，同页可登记第二批并打开逐条结果；
        放行后第二批保持可操作；网络中断重试同一批，预测与研判均幂等。
场景二：第一批被挡在第 17 条期间换阈值版本，新旧批次按各自实际采用的
        阈值版本分流，已完成条目保留原版本，归属与回查一致。
"""
import json
import sys
import threading
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000"


def call(method: str, path: str, payload=None, timeout=60):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode())


failures = []


def check(name: str, cond: bool, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")
    if not cond:
        failures.append(name)


# 置信度 0.2664（旧 0.3 低置信，新 0.2 高置信）与 0.1206（两版都低置信）
BORDER_OLD_LOW = "有截图显示企业内部通知，截图真实性尚未获得确认"
BORDER_BOTH_LOW = "网传部分区域出现供应紧张，具体情况仍在核实当中"
NORMAL = "公司发布季度财报，营收保持平稳增长，龙头企业市场地位稳固"


def text_list(n, special=None):
    items = [NORMAL] * n
    for seq, text in (special or {}).items():
        items[seq - 1] = text
    return items


def get_batch(batch_no):
    _, body = call("GET", f"/api/ai/analysis/batches/{batch_no}")
    return body


def wait_until_completed(batch_no, expected, timeout=40):
    """轮询批次直到已完成条数达到预期（ML 逐条处理需要时间）。"""
    deadline = time.time() + timeout
    view = None
    while time.time() < deadline:
        view = get_batch(batch_no)
        if view.get("completed", 0) >= expected:
            return view
        time.sleep(0.1)
    return view


# ======================================================================
# 场景一：64 条批次答复晚到，等待期间登记第二批
# ======================================================================
print("== 场景一：晚到答复不阻塞同页其他批次，重试幂等 ==")
texts64 = text_list(64, {7: BORDER_OLD_LOW, 33: BORDER_BOTH_LOW})

holder = {}


def submit_first():
    # 门控点设在第 64 条：前 63 条处理完后，最后一条回包挂到显式放行。
    status, body = call(
        "POST", "/api/ai/analysis/batches",
        {"texts": texts64, "source": "社交平台", "hold_before_seq": 64},
        timeout=120,
    )
    holder["status"], holder["body"] = status, body


t1 = threading.Thread(target=submit_first)
t1.start()

# 等第一批会话登记成功（处理已被门控挡住）
b1 = None
deadline = time.time() + 10
while time.time() < deadline and b1 is None:
    _, listing = call("GET", "/api/ai/analysis/batches")
    if listing.get("batches"):
        b1 = listing["batches"][0]["batch_no"]
    time.sleep(0.05)
check("64条第一批已登记", b1 is not None, str(b1))

# 让答复“晚到 800ms”：确认请求仍在途，并在等待期操作同页
time.sleep(0.8)
check("第一批答复晚到期间请求仍在途", t1.is_alive())

view1_pending = wait_until_completed(b1, 63)
check("等待期第一批前63条已逐条可查、第64条待处理",
      view1_pending["completed"] == 63
      and view1_pending["items"][63]["status"] == "待处理"
      and view1_pending["items"][62]["status"] == "已完成"
      and view1_pending["items"][0]["status"] == "已完成",
      f"completed={view1_pending['completed']}")

# 同页登记第二批（更小的批次，不设门控）
texts_b2 = text_list(10, {4: BORDER_BOTH_LOW})
status, view2 = call("POST", "/api/ai/analysis/batches",
                     {"texts": texts_b2, "source": "新华社"})
b2 = view2["batch_no"]
check("等待期间可登记另一批并拿到逐条结果",
      view2["ok"] and view2["completed"] == view2["total"] == 10, b2)
check("第二批消息号与第一批不共用（全局唯一）",
      {i["message_id"] for i in view1_pending["items"]}.isdisjoint(
          {i["message_id"] for i in view2["items"]}))

# 放行第一批旧答复
_, released = call("POST", "/api/ai/debug/gate/release", {"batch_no": b1})
check("旧答复已放行", released.get("ok") is True)
t1.join(timeout=30)
check("第一批放行后正常返回", not t1.is_alive() and holder["body"].get("ok"))
view1 = holder["body"]
check("第一批64条全部完成", view1["completed"] == 64)

# 第二批在第一批返回后仍可操作：重开逐条结果 + 再发第三批
view2_reopen = get_batch(b2)
check("第二批逐条结果可重开且数据一致",
      view2_reopen["completed"] == 10
      and view2_reopen["items"][3]["message_id"] == view2["items"][3]["message_id"])
status, view3 = call("POST", "/api/ai/analysis/batches",
                     {"texts": text_list(3), "source": ""})
check("第一批返回后同页仍可继续办理新批次", view3["ok"] and view3["total"] == 3)

# 网络中断后重试第一批：每条预测只记一次，研判不重复
_, predicts = call("GET", "/api/predict?size=200")
_, reviews = call("GET", "/api/review?size=200")
n_pred, n_rev = predicts["total"], reviews["total"]
status, retry1 = call("POST", "/api/ai/analysis/batches/retry",
                      {"texts": texts64, "batch_no": b1})
check("重试返回64条且本轮无新增处理",
      retry1["completed"] == 64 and retry1["processed_now"] == 0,
      f"processed_now={retry1.get('processed_now')}")
_, predicts2 = call("GET", "/api/predict?size=200")
_, reviews2 = call("GET", "/api/review?size=200")
check("重试后预测记录数不变", predicts2["total"] == n_pred,
      f"{n_pred} -> {predicts2['total']}")
check("重试后人工研判不重复入库", reviews2["total"] == n_rev,
      f"{n_rev} -> {reviews2['total']}")
keys = [p.get("幂等键") for p in predicts2["items"] if p.get("幂等键")]
check("预测幂等键唯一", len(keys) == len(set(keys)))
rkeys = [r.get("幂等键") for r in reviews2["items"] if r.get("幂等键")]
check("研判幂等键唯一", len(rkeys) == len(set(rkeys)))

# 低置信度预测确实写入人工研判，且批次/消息号/阈值版本可回查
item7 = next(i for i in view1["items"] if i["seq"] == 7)
item33 = next(i for i in view1["items"] if i["seq"] == 33)
check("第一批低置信条目进入人工研判",
      item7["is_low"] and item7["review_id"] is not None
      and item33["is_low"] and item33["review_id"] is not None,
      f"review7={item7['review_id']} review33={item33['review_id']}")
r7 = next((r for r in reviews2["items"]
           if r.get("批次号") == b1 and r.get("消息号") == item7["message_id"]), None)
check("研判工作台按批次号+消息号回查原条目",
      r7 is not None and r7["阈值版本"] == item7["threshold_version"],
      str(r7 and r7["登记编号"]))
p7 = next(p for p in predicts2["items"]
          if p.get("批次号") == b1 and str(p.get("批次序号")) == "7")
check("预测列表与研判工作台原消息归属一致",
      p7["消息号"] == item7["message_id"] == r7["消息号"])
_, messages = call("GET", "/api/message?size=200")
m7 = next((m for m in messages["items"] if m.get("登记编号") == item7["message_id"]), None)
check("原消息按消息号可回查且原文正确",
      m7 is not None and m7["消息原文"] == BORDER_OLD_LOW)
# 逐条结果展示实际标签/置信度/阈值
check("逐条结果含实际标签、置信度与采用阈值",
      all(i["label"] and float(i["confidence"]) >= 0 and i["threshold_version"]
          for i in view1["items"] if i["status"] == "已完成"))

# ======================================================================
# 场景二：阈值换版，未完成条目按受理阈值，新批次按新阈值
# ======================================================================
print("\n== 场景二：阈值换版后的生效优先级与逐条分流 ==")
_, cur0 = call("GET", "/api/ai/threshold/current")
old_version = cur0["登记编号"]
old_value = cur0["confidence"]

texts_s2 = text_list(20, {17: BORDER_OLD_LOW, 20: BORDER_BOTH_LOW})
holder2 = {}


def submit_s2():
    status, body = call(
        "POST", "/api/ai/analysis/batches",
        {"texts": texts_s2, "source": "社交平台", "hold_before_seq": 17},
        timeout=120,
    )
    holder2["status"], holder2["body"] = status, body


t2 = threading.Thread(target=submit_s2)
t2.start()
b3 = None
deadline = time.time() + 10
while time.time() < deadline and b3 is None:
    _, listing = call("GET", "/api/ai/analysis/batches")
    for sess in listing["batches"]:
        if sess["total"] == 20:
            b3 = sess["batch_no"]
    time.sleep(0.05)
check("场景二第一批已登记", b3 is not None, str(b3))
t2.join(timeout=3)
check("第一批第17条回包被挡住", t2.is_alive())
detail = wait_until_completed(b3, 16)
check("挡住时16条已完成、第17条待处理",
      detail["completed"] == 16 and detail["items"][16]["status"] == "待处理",
      f"completed={detail['completed']}")
# 已完成条目固化旧阈值
check("已完成条目保留原实际阈值版本",
      all(i["threshold_version"] == old_version for i in detail["items"][:16]))

# 发布新阈值 0.2
status, pub = call("POST", "/api/ai/threshold/publish",
                   {"name": "夜间收紧版", "confidence": 0.2})
check("新阈值版本已发布", pub.get("ok") is True)
_, cur1 = call("GET", "/api/ai/threshold/current")
check("当前生效切换为新版本",
      cur1["登记编号"] != old_version and abs(cur1["confidence"] - 0.2) < 1e-9,
      f"{cur1['登记编号']}={cur1['confidence']}")

# 第二批：独立结果，按新阈值
texts_s2b = text_list(8, {3: BORDER_BOTH_LOW, 5: BORDER_OLD_LOW})
status, view_b = call("POST", "/api/ai/analysis/batches",
                      {"texts": texts_s2b, "source": "社交平台"})
b4 = view_b["batch_no"]
check("换版后第二批独立受理完成", view_b["completed"] == view_b["total"] == 8)
check("第二批采用新阈值版本",
      view_b["threshold_snapshot"]["登记编号"] == cur1["登记编号"])
b5 = next(i for i in view_b["items"] if i["seq"] == 5)
b3i = next(i for i in view_b["items"] if i["seq"] == 3)
check("第二批0.2664消息按新阈值0.2自动通过",
      b5["is_low"] is False and b5["review_id"] is None,
      f"conf={b5['confidence']} th={b5['threshold_value']}")
check("第二批0.2357消息按新阈值仍需人工研判",
      b3i["is_low"] is True and b3i["review_id"] is not None)

# 放行第一批：剩余条目继续按本批受理的旧阈值办理
_, rel = call("POST", "/api/ai/debug/gate/release", {"batch_no": b3})
check("第一批旧回包已放行", rel.get("ok") is True)
t2.join(timeout=30)
final1 = holder2["body"]
check("第一批放行后全部完成", final1["completed"] == 20)
check("第一批所有条目沿用受理阈值版本",
      all(i["threshold_version"] == old_version for i in final1["items"]),
      old_version)
i17 = next(i for i in final1["items"] if i["seq"] == 17)
i20 = next(i for i in final1["items"] if i["seq"] == 20)
check("第一批第17条按旧阈值0.3真实分流进人工研判",
      i17["is_low"] and i17["review_id"] is not None
      and abs(float(i17["threshold_value"]) - old_value) < 1e-9,
      f"conf={i17['confidence']} th={i17['threshold_value']}")
check("第一批第20条同样按旧阈值进研判", i20["is_low"] and i20["review_id"])

# 重开两个批次，记录都在
reopen1 = get_batch(b3)
reopen2 = get_batch(b4)
check("重开后第一批第17条分流记录保留",
      reopen1["items"][16]["review_id"] == i17["review_id"])
check("重开后第二批独立结果保留",
      reopen2["items"][4]["is_low"] is False
      and reopen2["items"][2]["review_id"] == b3i["review_id"])

# 两批研判互不串号
_, reviews_final = call("GET", "/api/review?size=200")
b3_reviews = {r["消息号"] for r in reviews_final["items"] if r.get("批次号") == b3}
b4_reviews = {r["消息号"] for r in reviews_final["items"] if r.get("批次号") == b4}
check("两批人工研判消息号互不重叠", b3_reviews.isdisjoint(b4_reviews))

print(f"\n总计失败: {len(failures)}")
if failures:
    print("失败项:", "；".join(failures))
sys.exit(1 if failures else 0)
