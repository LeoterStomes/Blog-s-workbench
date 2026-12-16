import unittest
from unittest.mock import Mock, patch

from services import rag_service


def empty_results():
    return {"ids": [[]], "metadatas": [[]], "documents": [[]], "distances": [[]]}


class RagSearchTest(unittest.TestCase):
    def setUp(self):
        with rag_service._query_cache_lock:
            rag_service._query_cache.clear()

    def test_search_all_embeds_query_once_for_both_collections(self):
        collection = Mock()
        collection.query.return_value = empty_results()
        with (
            patch.object(rag_service, "_query_vector", return_value=[0.1, 0.2]) as vector,
            patch.object(rag_service, "_ensure_collection", return_value=collection) as ensure,
        ):
            results = rag_service.search_all("Linux 命令", 5)
        self.assertEqual(results, [])
        vector.assert_called_once_with("Linux 命令")
        self.assertEqual(
            [call.args[0] for call in ensure.call_args_list],
            [rag_service.ARTICLES_COLLECTION, rag_service.DOCS_COLLECTION],
        )

    def test_query_vector_cache_reuses_repeated_query(self):
        embed = Mock(return_value=[[0.3, 0.4]])
        with patch.object(rag_service, "_get_embedding_fn", return_value=embed):
            first = rag_service._query_vector("same query")
            second = rag_service._query_vector("same query")
        self.assertEqual(first, second)
        embed.assert_called_once_with(["same query"])


if __name__ == "__main__":
    unittest.main()

