"""关键词提取器：为预测提供判断依据（evidence）。

从文本中提取对分类贡献最大的关键词/短语，作为模型决策的解释。
支持多种提取策略：
- TF 权重提取：基于词频的 top-k 关键词
- 标签特征词匹配：在预定义标签特征词中搜索
- 上下文片段：提取关键词周围的上下文文本
"""
from __future__ import annotations

from collections import Counter
import re
from typing import Any

from app.ml.vectorizer import _tokenize


# 分句模式
_SENT_PATTERN = re.compile(r"[^。！？.!?\n]+[。！？.!?\n]?")


# 各标签在舆情场景中的高权重特征词
LABEL_KEYWORDS: dict[str, list[str]] = {
    "正面舆情": [
        "突破", "好评", "利好", "增长", "创新", "获奖", "认可",
        "提升", "拓展", "圆满", "巩固", "合作", "领先", "扶持",
        "荣膺", "丰收", "突破性", "里程碑", "标杆",
    ],
    "负面舆情": [
        "投诉", "曝光", "暴跌", "危机", "违规", "调查", "裁员",
        "泄漏", "罚款", "事故", "造假", "制裁", "维权", "失败",
        "崩盘", "跌落", "亏损", "涉嫌", "恶化", "淘汰",
    ],
    "中性报道": [
        "发布", "公布", "调整", "优化", "出台", "规范", "例行",
        "披露", "报告", "论证", "预计", "规划", "评估", "统计",
        "签约", "调研", "披露",
    ],
    "虚假谣言": [
        "网传", "据称", "爆料", "冒充", "伪造", "虚假", "捏造",
        "恶意", "扩散", "转发", "未经证实", "截图", "合成",
        "造谣", "传谣", "煽动",
    ],
    "政策解读": [
        "政策", "法规", "管理办法", "指导意见", "通知", "公告",
        "国务院", "发改委", "工信部", "出台", "印发", "施行",
        "征求意见", "监督管理", "部门规章",
    ],
}


def tokenize_text(text: str) -> list[str]:
    """对文本进行分词，返回 token 列表。"""
    return _tokenize(text)


def extract_keywords(
    text: str,
    top_k: int = 10,
    label: str = "",
) -> dict[str, Any]:
    """从文本中提取 top-k 关键词及其权重。

    Args:
        text: 输入文本
        top_k: 返回关键词数量
        label: 预测标签（用于标签特征词匹配）

    Returns:
        dict with:
        - tokens: [{"token": str, "tf": int, "category": str}, ...]
        - label_matches: 命中的标签特征词
        - summary: 文本摘要片段
    """
    tokens = _tokenize(text)
    tf = Counter(tokens)
    sorted_tokens = tf.most_common(top_k)

    result_tokens = []
    for token, count in sorted_tokens:
        category = "tf"
        if label and token in LABEL_KEYWORDS.get(label, []):
            category = "label_feature"
        result_tokens.append({"token": token, "tf": count, "category": category})

    # 标签特征词匹配
    label_matches = []
    if label and label in LABEL_KEYWORDS:
        text_clean = text.replace(" ", "")
        for kw in LABEL_KEYWORDS[label]:
            if kw in text_clean:
                label_matches.append(kw)

    # 提取部分文本作为上下文摘要
    sentences = _SENT_PATTERN.findall(text)
    snippet = "".join(sentences[:2]).strip() if sentences else text[:200]

    return {
        "tokens": result_tokens,
        "label_matches": label_matches,
        "match_count": len(label_matches),
        "snippet": snippet,
        "top_k": top_k,
    }


def extract_keywords_for_batch(
    texts: list[str], labels: list[str] | None = None
) -> list[dict[str, Any]]:
    """批量提取关键词。"""
    if labels is None:
        labels = [""] * len(texts)
    return [
        extract_keywords(text, label=label)
        for text, label in zip(texts, labels)
    ]