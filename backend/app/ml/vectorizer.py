"""TF-IDF 向量化器：将文本转换为稀疏特征向量，用于余弦相似度分类。

基于纯 Python 实现，无外部依赖，可在任意环境运行。
先对文本做 jieba 式切分（以中文字符和标点为边界），统计词频，
再计算逆文档频率，输出带权重的词向量。
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any


_CHAR_PATTERN = re.compile(r"[\u4e00-\u9fff]+|[a-zA-Z]+|[0-9]+")


def _tokenize(text: str) -> list[str]:
    """简易中文分词：按中文字符边界 + 标点符号切分。

    对每个连续的中文块逐字符切词，字母数字按块保留。
    过滤单字和停用词。
    """
    tokens: list[str] = []
    for block in _CHAR_PATTERN.findall(text):
        if block.isascii():
            if len(block) >= 2:
                tokens.append(block.lower())
        else:
            for ch in block:
                tokens.append(ch)
    # 构建双字组合
    bigrams: list[str] = []
    for i in range(len(tokens) - 1):
        bigrams.append(tokens[i] + tokens[i + 1])
    return tokens + bigrams


STOP_WORDS = frozenset({
    "的", "了", "在", "是", "我", "有", "和", "就", "不", "人", "都", "一",
    "一个", "这", "他", "也", "我们", "这个", "上", "中", "地", "为", "个",
    "与", "及", "或", "但", "而", "从", "到", "被", "把", "让", "将",
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "could",
    "should", "may", "might", "can", "shall", "to", "of", "in", "for",
    "on", "with", "at", "by", "from", "it", "its", "this", "that",
})


class TFIDFVectorizer:
    """自定义 TF-IDF 向量化器。

    特点：
    - 无外部库依赖，纯 Python 实现
    - 支持增量词汇表构建和批量编码
    - 输出稠密向量用于余弦相似度计算
    """

    def __init__(self, max_features: int = 500):
        self.vocabulary: dict[str, int] = {}
        self.idf: dict[str, float] = {}
        self.max_features = max_features
        self._doc_count = 0

    def fit(self, documents: list[str]) -> "TFIDFVectorizer":
        """从文档集合中学习词汇表和 IDF 权重。"""
        # 统计每个词在多少篇文档中出现
        doc_freq: Counter[str] = Counter()
        for doc in documents:
            tokens = set(_tokenize(doc))
            for token in tokens:
                if token not in STOP_WORDS:
                    doc_freq[token] += 1

        self._doc_count = len(documents)

        # 按文档频率排序，取 top max_features 构建词汇表
        sorted_terms = sorted(
            doc_freq.items(), key=lambda x: (-x[1], x[0])
        )[:self.max_features]
        self.vocabulary = {term: idx for idx, (term, _) in enumerate(sorted_terms)}

        # 计算 IDF = log((N + 1) / (df + 1)) + 1
        for term, idx in self.vocabulary.items():
            df = doc_freq.get(term, 0)
            self.idf[term] = math.log((self._doc_count + 1) / (df + 1)) + 1

        return self

    def transform(self, text: str) -> list[float]:
        """将单篇文本转换为 TF-IDF 向量。"""
        tokens = _tokenize(text)
        term_freq: Counter[str] = Counter(tokens)
        total = max(len(tokens), 1)

        vector = [0.0] * len(self.vocabulary)
        for term, idx in self.vocabulary.items():
            if term not in STOP_WORDS:
                tf = term_freq.get(term, 0) / total
                vector[idx] = tf * self.idf.get(term, 1.0)
        return vector

    def get_feature_names(self) -> list[str]:
        """返回词汇表（按索引顺序）。"""
        return sorted(self.vocabulary, key=self.vocabulary.get)

    @property
    def vocab_size(self) -> int:
        return len(self.vocabulary)


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """计算两个向量的余弦相似度。

    返回 [-1, 1] 之间的值，越接近 1 越相似。
    """
    if len(vec_a) != len(vec_b):
        raise ValueError(f"向量维度不匹配: {len(vec_a)} vs {len(vec_b)}")
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)