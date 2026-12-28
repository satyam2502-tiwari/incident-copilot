"""Search incident chunks by meaning, by keywords, or by both."""

import re

import numpy as np
from rank_bm25 import BM25Okapi
from sentence_transformers import CrossEncoder, SentenceTransformer

from .chunker import load_chunks


class Searcher:
    def __init__(self, knowledge_dir):
        self.chunks = load_chunks(knowledge_dir)
        texts = [chunk["text"] for chunk in self.chunks]

        # A small local model. Normalized vectors make cosine similarity
        # the same as a dot product, which is just multiplication and a sum.
        self.model = SentenceTransformer("all-MiniLM-L6-v2")
        self.embeddings = np.asarray(
            self.model.encode(texts, normalize_embeddings=True)
        )

        tokenized = [self.tokenize(text) for text in texts]
        self.bm25 = BM25Okapi(tokenized)

        # Reads the alert and a chunk together. Slower than hybrid search,
        # so rerank_rank only sends it a short list of candidates.
        self.reranker = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")

    def tokenize(self, text):
        """Split text into lowercase words. Underscores stay, so ECONNREFUSED is one token."""
        return re.findall(r"[a-z0-9_]+", text.lower())

    def vector_rank(self, query):
        """Chunk indices, best meaning-match first."""
        query_vector = self.model.encode([query], normalize_embeddings=True)[0]
        scores = self.embeddings @ np.asarray(query_vector)
        return np.argsort(-scores).tolist()

    def keyword_rank(self, query):
        """Chunk indices, best keyword-match first."""
        scores = self.bm25.get_scores(self.tokenize(query))
        return np.argsort(-scores).tolist()

    def hybrid_rank(self, query, k=60):
        """Combine the two rankings with Reciprocal Rank Fusion.

        A chunk that is near the top of either list gets a high score.
        position 0 is the best result, so its term is 1 / (k + 1).
        """
        scores = {}
        for ranking in (self.vector_rank(query), self.keyword_rank(query)):
            for position, index in enumerate(ranking):
                scores[index] = scores.get(index, 0.0) + 1.0 / (k + position + 1)
        return sorted(scores, key=lambda index: scores[index], reverse=True)

    def rerank_rank(self, query, candidates=15):
        """Re-score the top hybrid hits. Highest relevance first."""
        shortlist = self.hybrid_rank(query)[:candidates]
        pairs = [(query, self.chunks[index]["text"]) for index in shortlist]
        scores = self.reranker.predict(pairs)
        # argsort is lowest-first; the minus sign flips that.
        order = np.argsort(-np.asarray(scores))
        return [shortlist[position] for position in order]

    def search(self, query, mode="hybrid", top_k=3):
        """Return the top documents for this query.

        Only the best chunk from each file is kept, so one incident
        cannot fill the whole result list.
        """
        rankers = {
            "vector": self.vector_rank,
            "keyword": self.keyword_rank,
            "hybrid": self.hybrid_rank,
            "rerank": self.rerank_rank,
        }
        if mode not in rankers:
            raise ValueError("mode must be 'vector', 'keyword', 'hybrid', or 'rerank'")
        ranking = rankers[mode](query)

        results = []
        seen = set()
        for index in ranking:
            chunk = self.chunks[index]
            if chunk["source"] in seen:
                continue
            seen.add(chunk["source"])
            results.append({"source": chunk["source"], "text": chunk["text"]})
            if len(results) == top_k:
                break
        return results
