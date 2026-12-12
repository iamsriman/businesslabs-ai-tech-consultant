import unittest

from article_extractor import extract_article


HTML = b'''<div class="breadcrumb">
<a href="/support/solutions">Solution home</a>
<a href="/support/solutions/12">Category A</a>
<a href="/support/solutions/folders/34">Folder B</a></div>
<article class="article-body" id="article-body"><h1>Example</h1>
<p class="the-article-link">Navigation link</p><p>Introduction.</p>
<h2>Setup</h2><ol><li>First step</li></ol>
<p><img data-id="1" src="https://cdn.example/screenshot.png" alt="An instruction image"></p>
<table><tr><th>Name</th><td>Value</td></tr></table>
</article>'''


class ExtractArticleTests(unittest.TestCase):
    def test_extracts_main_content_and_instructional_images(self):
        record = extract_article(HTML, "https://example.test/article")
        self.assertEqual(record["title"], "Example")
        self.assertEqual(record["category"], "Category A")
        self.assertEqual(record["folder"], "Folder B")
        self.assertEqual(record["screenshots"][0]["section_heading"], "Setup")
        self.assertIn("<ol>", record["sections"][1]["content_html"])
        self.assertIn("<table>", record["sections"][1]["content_html"])


if __name__ == "__main__":
    unittest.main()
