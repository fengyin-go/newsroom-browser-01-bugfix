"""舆情文本分类器：基于 TF-IDF + 余弦相似度的文本分类。

核心业务流程：
1. 训练/加载模型：从标注样本中学习各标签的质心向量
2. 分类：计算输入文本与各标签质心的余弦相似度
3. 黑名单过滤：黑名单词匹配 → 降低置信度或改判
4. 白名单增强：白名单来源 → 提升置信度
5. 低置信度阈值：低于阈值 → 转人工研判
"""
from __future__ import annotations

import math
from typing import Any

from app.ml.vectorizer import (
    TFIDFVectorizer,
    cosine_similarity,
    _tokenize,
)


# ============================================================
# 内置训练语料（舆情场景语义标签）
# ============================================================
DEFAULT_TRAINING: dict[str, list[str]] = {
    "正面舆情": [
        "公司业绩超出预期，股价大涨，投资者信心倍增",
        "新产品发布获得市场广泛好评，用户口碑持续走高",
        "政府出台扶持政策，行业迎来重大利好，发展前景广阔",
        "企业社会责任报告获评A级，品牌声誉显著提升",
        "技术创新取得突破，专利数量行业领先，技术壁垒巩固",
        "合作签约仪式圆满举行，战略联盟进一步深化",
        "企业荣获国家级奖项，行业地位进一步巩固",
        "市场占有率稳步提升，海外业务拓展顺利推进",
        "用户满意度调查显示好评率达新高",
        "公司高管获评年度最佳领导者，管理团队获认可",
    ],
    "负面舆情": [
        "产品质量问题引发大量投诉，消费者权益受损引发关注",
        "安全事故频发，监管部门介入调查，企业运营受冲击",
        "财务数据造假被曝光，股价暴跌，投资者信心崩溃",
        "品牌声誉危机持续发酵，社交媒体负面言论呈爆发式增长",
        "环保违规被罚款并责令停产整顿，舆论压力持续加大",
        "公司裁员千人引发业界震动，员工集体维权事件升级",
        "数据泄露事件造成数亿用户信息外流，面临巨额赔偿",
        "被列入实体清单，出口业务受阻，供应链面临断裂风险",
        "高管管理不善导致业绩大幅下滑，公司治理遭到质疑",
        "客户投诉量激增，质量监督部门启动专项整治行动",
    ],
    "中性报道": [
        "公司发布季度财报，营收保持平稳，利润小幅波动",
        "行业白皮书发布，市场规模持续扩大，竞争格局未变",
        "企业完成常规组织架构调整，业务线优化整合",
        "监管部门发布行业新规，规范市场秩序，引导健康发展",
        "企业发布例行公告，信息披露符合监管要求",
        "行业会议召开，多位专家分享观点，展望技术趋势",
        "公司与多家机构签署合作意向，具体方案尚在论证中",
        "企业年度报告出炉，各项指标符合预期，无重大变化",
        "市场调研显示消费者偏好正在转变，行业面临转型窗口",
        "企业发布品牌升级计划，启动战略转型布局",
    ],
    "虚假谣言": [
        "某知名企业即将破产清算，内部消息称资金链已断裂",
        "爆料称监管部门将关停整个行业，内部文件流出",
        "网传某产品含致癌物质，已有多人出现严重不良反应",
        "据称某高管携带巨款潜逃海外，公司内部已经大乱",
        "未经证实的消息称某企业涉嫌违规经营，即将被查处",
        "社交平台大量转发某企业倒闭的虚假截图",
        "伪造的公告声称某企业被吊销经营许可证",
        "冒充官方发布的虚假通知引发市场恐慌",
        "恶意编造的企业食品安全事故在网络扩散",
        "AI合成的假视频声称某企业工厂发生爆炸",
    ],
    "政策解读": [
        "国务院常务会议审议通过新的产业扶持政策",
        "发改委发布关于优化营商环境的指导意见",
        "商务部出台促进数字贸易发展的若干措施",
        "工信部印发《智能制造发展规划》明确阶段目标",
        "央行发布最新货币政策执行报告，释放重要信号",
        "国家税务总局发布减税降费最新政策解读",
        "生态环境部公布碳排放交易管理办法征求意见稿",
        "证监会发布上市公司信息披露新指引",
        "网信办出台互联网信息内容管理新规定",
        "人社部发布新型就业形态劳动者权益保障办法",
    ],
}


class SentimentClassifier:
    """舆情文本分类器。

    属性:
        labels: 分类标签列表
        centroids: 每个标签的质心向量
        feature_names: 词汇表
        version: 模型版本号
        vectorizer_: 训练好的向量化器
    """

    def __init__(
        self,
        training_data: dict[str, list[str]] | None = None,
        version: str = "v1.0.0",
    ):
        self.labels: list[str] = []
        self.centroids: dict[str, list[float]] = {}
        self.feature_names: list[str] = []
        self.version = version
        self.vectorizer_: TFIDFVectorizer | None = None
        self._accuracy: float = 0.0
        self._confusion_matrix: dict[str, dict[str, int]] = {}

        if training_data is not None:
            self.train(training_data)

    def train(self, training_data: dict[str, list[str]]) -> dict[str, object]:
        """训练模型：从标注数据中学习各标签的质心向量。

        返回训练统计信息。
        """
        self.labels = list(training_data.keys())
        all_docs = []
        for docs in training_data.values():
            all_docs.extend(docs)

        # 训练向量化器
        self.vectorizer_ = TFIDFVectorizer(max_features=500)
        self.vectorizer_.fit(all_docs)
        self.feature_names = self.vectorizer_.get_feature_names()

        # 计算每个标签的质心向量
        for label, docs in training_data.items():
            vectors = [self.vectorizer_.transform(doc) for doc in docs]
            if vectors:
                dim = len(vectors[0])
                centroid = [0.0] * dim
                for vec in vectors:
                    for i in range(dim):
                        centroid[i] += vec[i]
                for i in range(dim):
                    centroid[i] /= len(vectors)
                self.centroids[label] = centroid

        return {
            "labels": len(self.labels),
            "vocab_size": self.vectorizer_.vocab_size,
            "total_docs": len(all_docs),
        }

    def predict(self, text: str) -> dict[str, Any]:
        """对输入文本进行分类预测。

        返回:
            dict with keys:
            - label: 预测标签
            - confidence: 置信度
            - scores: 所有标签的分数
            - top_tokens: 对该标签贡献最大的top tokens
            - is_low_confidence: 是否低置信度
        """
        if not self.centroids or not self.vectorizer_:
            return {
                "label": "未知",
                "confidence": 0.0,
                "scores": {},
                "top_tokens": [],
                "is_low_confidence": True,
            }

        vec = self.vectorizer_.transform(text)
        scores: dict[str, float] = {}
        best_label, best_score = "未知", -1.0

        for label, centroid in self.centroids.items():
            sim = cosine_similarity(vec, centroid)
            scores[label] = round(max(0, sim), 4)
            if sim > best_score:
                best_score = sim
                best_label = label

        # 提取对该标签贡献最大的 token
        top_tokens = self._extract_top_tokens(text, vec, best_label)

        return {
            "label": best_label,
            "confidence": round(best_score, 4),
            "scores": scores,
            "top_tokens": top_tokens,
            "is_low_confidence": best_score < 0.3,
        }

    def predict_with_rules(
        self,
        text: str,
        blacklist_words: list[str] | None = None,
        whitelist_sources: list[str] | None = None,
        source: str = "",
        threshold: float = 0.3,
    ) -> dict[str, Any]:
        """带规则引擎的增强分类。

        规则链:
        1. 黑名单词匹配 → 置信度衰减
        2. 白名单来源 → 置信度提升
        3. 阈值判断 → 低置信度标记
        """
        result = self.predict(text)
        confidence = result["confidence"]
        label = result["label"]

        # 黑名单过滤：文本含黑名单词 → 大幅降低置信度
        blacklist_hits = []
        if blacklist_words:
            text_lower = text.lower()
            for word in blacklist_words:
                if word.lower() in text_lower:
                    blacklist_hits.append(word)
            if blacklist_hits:
                confidence *= 0.4  # 黑名单命中打四折

        # 白名单增强：来源在白名单内 → 提升置信度
        whitelist_boost = 1.0
        if whitelist_sources and source:
            for ws in whitelist_sources:
                if ws in source:
                    whitelist_boost = 1.3
                    break

        adjusted_confidence = min(round(confidence * whitelist_boost, 4), 1.0)

        result["confidence"] = adjusted_confidence
        result["adjusted_confidence"] = adjusted_confidence
        result["blacklist_hits"] = blacklist_hits
        result["whitelist_boost"] = whitelist_boost
        result["is_low_confidence"] = adjusted_confidence < threshold
        result["threshold"] = threshold

        return result

    def _extract_top_tokens(
        self, text: str, vec: list[float], label: str
    ) -> list[dict[str, Any]]:
        """提取对指定标签贡献最大的 top-k 关键词。
        
        返回关键词列表，每个词包含 token、权重和该词在标签质心中的权重。
        """
        centroid = self.centroids.get(label, [])
        if not centroid:
            # 回退到纯 TF 提取
            tokens = _tokenize(text)
            token_scores = [(t, 1.0) for t in tokens[:10]]
        else:
            dim = min(len(vec), len(centroid))
            token_scores = []
            for idx in range(dim):
                if vec[idx] > 0 and centroid[idx] > 0:
                    combined = vec[idx] * centroid[idx]
                    if self.feature_names and idx < len(self.feature_names):
                        token_scores.append((self.feature_names[idx], combined))

        token_scores.sort(key=lambda x: -x[1])
        return [
            {"token": t, "weight": round(w, 6)} for t, w in token_scores[:15]
        ]

    def get_confidence_distribution(self, texts: list[str]) -> dict[str, Any]:
        """分析多个文本的置信度分布。

        返回各置信区间的计数，用于前端可视化。
        """
        results = [self.predict(t) for t in texts]
        dist = {
            "0.0-0.2": 0, "0.2-0.4": 0, "0.4-0.6": 0,
            "0.6-0.8": 0, "0.8-1.0": 0,
        }
        labels_count: dict[str, int] = {}
        for r in results:
            c = r["confidence"]
            if c < 0.2:
                dist["0.0-0.2"] += 1
            elif c < 0.4:
                dist["0.2-0.4"] += 1
            elif c < 0.6:
                dist["0.4-0.6"] += 1
            elif c < 0.8:
                dist["0.6-0.8"] += 1
            else:
                dist["0.8-1.0"] += 1
            lbl = r["label"]
            labels_count[lbl] = labels_count.get(lbl, 0) + 1

        return {
            "total": len(texts),
            "distribution": dist,
            "labels": labels_count,
            "avg_confidence": round(
                sum(r["confidence"] for r in results) / max(len(results), 1), 4
            ),
        }

    def evaluate(
        self, test_data: dict[str, list[str]]
    ) -> dict[str, Any]:
        """在测试集上评估模型性能。

        返回准确率、混淆矩阵、各标签精确率/召回率。
        """
        total, correct = 0, 0
        self._confusion_matrix = {}
        for label in self.labels:
            self._confusion_matrix[label] = {l: 0 for l in self.labels}

        for true_label, docs in test_data.items():
            for doc in docs:
                result = self.predict(doc)
                total += 1
                pred_label = result["label"]
                if pred_label == true_label:
                    correct += 1
                if pred_label in self._confusion_matrix.get(true_label, {}):
                    self._confusion_matrix[true_label][pred_label] += 1

        self._accuracy = correct / max(total, 1)
        return {
            "accuracy": round(self._accuracy, 4),
            "total": total,
            "correct": correct,
            "confusion_matrix": self._confusion_matrix,
            "labels": {
                label: {"precision": round(self._calc_precision(label), 4)}
                for label in self.labels
            },
        }

    def _calc_precision(self, label: str) -> float:
        tp = self._confusion_matrix.get(label, {}).get(label, 0)
        fp = sum(
            self._confusion_matrix.get(l, {}).get(label, 0)
            for l in self._confusion_matrix if l != label
        )
        return tp / max(tp + fp, 1)


# ============================================================
# 全局分类器单例
# ============================================================
_classifier_instance: SentimentClassifier | None = None


def get_classifier() -> SentimentClassifier:
    """获取全局分类器实例（懒加载 + 默认训练）。"""
    global _classifier_instance
    if _classifier_instance is None:
        _classifier_instance = SentimentClassifier(
            training_data=DEFAULT_TRAINING,
            version="v1.0.0",
        )
        _classifier_instance.evaluate(DEFAULT_TRAINING)
    return _classifier_instance


def classify_text(text: str) -> dict[str, Any]:
    """快捷方法：单文本分类。"""
    return get_classifier().predict(text)


def batch_classify(texts: list[str]) -> list[dict[str, Any]]:
    """快捷方法：批量分类。"""
    return [get_classifier().predict(t) for t in texts]


def reload_classifier(training_data: dict[str, list[str]] | None = None) -> SentimentClassifier:
    """重新训练分类器（模型版本切换时使用）。"""
    global _classifier_instance
    data = training_data or DEFAULT_TRAINING
    _classifier_instance = SentimentClassifier(training_data=data, version="v2.0.0")
    _classifier_instance.evaluate(data)
    return _classifier_instance