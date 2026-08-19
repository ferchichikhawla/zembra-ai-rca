import sys
import os
import hashlib
from tavily import TavilyClient

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


class WebSearchAgent:
    """
    Agent de recherche web via Tavily.

    Sources prioritaires : Stack Overflow, Reddit, blogs scraping spécialisés.
    Retourne des chunks de texte propre, prêts pour le reranker.
    """

    RELIABILITY_SCORES = {
        "stackoverflow":   0.90,
        "stackexchange":   0.88,
        "reddit":          0.70,
        "other":           0.40,
    }

    CHUNK_SIZE:    int = 800
    CHUNK_OVERLAP: int = 100

    def __init__(self, api_key=None):
        key = api_key or os.environ.get("TAVILY_API_KEY")
        if not key:
            raise ValueError("TAVILY_API_KEY manquante.")
        self.client = TavilyClient(api_key=key)

    def _get_reliability_score(self, url: str) -> float:
        url = url.lower()
        if "stackoverflow.com" in url or "stackexchange.com" in url:
            return self.RELIABILITY_SCORES["stackoverflow"]
        if "reddit.com" in url:
            return self.RELIABILITY_SCORES["reddit"]
        return self.RELIABILITY_SCORES["other"]

    def search(self, query: str) -> list[dict]:
        """
        Recherche Tavily → retourne des chunks texte propres.

        Sources : Stack Overflow et Reddit uniquement.
        Si Tavily ne trouve rien sur ces domaines, il retourne des résultats
        d'autres sources — le reranker (BM25 + cosine) filtre par pertinence.
        """
        kwargs = {
            "query":               query,
            "search_depth":        "advanced",
            "max_results":         10,
            "include_raw_content": True,
            "include_answer":      False,
            "include_domains":     ["stackoverflow.com", "reddit.com"],
        }

        try:
            print(f"   [Tavily] Search: '{query[:60]}...'")
            response = self.client.search(**kwargs)
        except Exception as e:
            print(f"   [Tavily] Error: {e}")
            return []

        results = []
        seen_hashes: set[str] = set()

        for r in response.get("results", []):
            url         = r.get("url", "")
            # Prefer raw_content (full extracted clean text) over content (short snippet)
            content     = (r.get("raw_content") or r.get("content") or "").strip()
            title       = r.get("title", "")
            reliability = self._get_reliability_score(url)

            if not content:
                continue

            # Découpage en chunks pour maximiser la diversité après déduplication
            for chunk in self._chunk_text(content, title):
                h = hashlib.md5(chunk[:200].encode()).hexdigest()
                if h in seen_hashes:
                    continue
                seen_hashes.add(h)

                results.append({
                    "url":         url,
                    "text":        chunk,       # ✅ champ 'text' attendu par RetrievalAgent
                    "title":       title,
                    "reliability": reliability,
                    "source_type": "community",
                })

        return results

    def _chunk_text(self, text: str, title: str = "", ) -> list[str]:
        """
        Découpe un texte long en chunks avec overlap.
        Chaque chunk commence par le titre pour conserver le contexte.
        """
        words  = text.split()
        chunks = []
        step   = self.CHUNK_SIZE - self.CHUNK_OVERLAP

        if len(words) <= self.CHUNK_SIZE:
            # Texte court → un seul chunk
            prefix = f"{title} | " if title else ""
            chunks.append((prefix + text).strip())
            return chunks

        for i in range(0, len(words), step):
            window = words[i : i + self.CHUNK_SIZE]
            if len(window) < 50:   # chunk trop petit → ignoré
                break
            prefix = f"{title} | " if title else ""
            chunks.append((prefix + " ".join(window)).strip())

        return chunks