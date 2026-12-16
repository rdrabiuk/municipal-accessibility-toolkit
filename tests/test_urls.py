import unittest
from pathlib import Path

from crawler_config import load_config
from municipal_crawler import normalize_url


class URLTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = load_config(Path(__file__).resolve().parents[1] / "configs/example.json")
        cls.root = "https://town-a.example"

    def url(self, href):
        return normalize_url(href, self.config, self.root + "/boards/minutes/?year=2026")

    def test_url01_relative(self):
        self.assertEqual(self.url("../report.pdf"), self.root + "/boards/report.pdf")
        self.assertEqual(self.url("a//b"), self.root + "/boards/minutes/a//b")
        self.assertEqual(self.url("../../.."), self.root + "/")

    def test_url02_fragments(self):
        self.assertEqual(self.url("#top"), self.root + "/boards/minutes/?year=2026")
        self.assertEqual(self.url("/report#first"), self.url("/report#last"))

    def test_url03_case(self):
        self.assertEqual(self.url("HTTPS://TOWN-A.EXAMPLE:443/ABC"), self.root + "/ABC")

    def test_url04_host_identity(self):
        self.assertEqual(self.url("//www.town-a.example"), "https://www.town-a.example/")
        self.assertNotEqual(self.url("//www.town-a.example"), self.url("/"))

    def test_url05_unlisted_subdomain(self):
        self.assertIsNone(self.url("//other.town-a.example/path"))

    def test_url06_similar_hostname(self):
        self.assertIsNone(self.url("https://town-a.example.other.example/"))

    def test_url07_schemes(self):
        for href in ("http://town-a.example/", "javascript:void(0)", "file:///tmp/a",
                     "mailto:person@town-a.example", "data:text/plain,x"):
            self.assertIsNone(self.url(href))

    def test_url08_credentials(self):
        for user in ("user", "name:password", ""):
            self.assertIsNone(self.url(f"https://{user}@town-a.example/"))

    def test_url09_ports(self):
        for port in ("", "80", "8443", "99999", "invalid"):
            self.assertIsNone(self.url(f"//town-a.example:{port}/"))

    def test_url10_query_identity(self):
        query = "?b=2&a=1&a=&q=a+b%20c&utm_source=x"
        self.assertEqual(self.url(query), self.root + "/boards/minutes/" + query)
        self.assertEqual(self.url("/x?"), self.root + "/x?")
        self.assertNotEqual(self.url("/x?y=1"), self.url("/x?y=2"))

    def test_url11_paths(self):
        for path in ("/a", "/a/", "/a//b", "/a;b", "/A%20B"):
            self.assertEqual(self.url(path), self.root + path)

    def test_url12_malformed(self):
        for href in (None, "", "https://[", "https:/path", "///evil.example", "//",
                     "/a b", "/a\\b", "/a\nb", "/%zz", "/%FF", "/a/%2e%2e/admin",
                     "/a%2fb", "/a%5cb", "/%00", "https://town-a.example／other"):
            with self.subTest(href=href):
                self.assertIsNone(self.url(href))

    def test_exclusion_boundaries(self):
        for href in ("/admin", "/admin/?q=1", "../../admin/file.pdf", "/%61dmin/a"):
            self.assertIsNone(self.url(href))
        self.assertEqual(self.url("/administrator"), self.root + "/administrator")
        self.assertEqual(self.url("/Admin"), self.root + "/Admin")

    def test_invalid_base(self):
        self.assertIsNone(normalize_url("child", self.config, "https://town-b.example/"))
        self.assertIsNone(normalize_url("child", self.config))

    def test_scheme_relative_requires_authorized_base(self):
        link = "//www.town-a.example/path"
        self.assertIsNone(normalize_url(link, self.config))
        self.assertIsNone(normalize_url(link, self.config, "http://town-a.example/"))
        self.assertEqual(self.url(link), "https:" + link)

    def test_relative_path_spelling_and_query(self):
        base = self.root + "/boards//files/index.html?old=1"
        cases = {
            "./a%20b//": "/boards//files/a%20b//",
            "../%41.pdf?b=2&a=1&a=0#p": "/boards//%41.pdf?b=2&a=1&a=0",
            "./": "/boards//files/",
            "?": "/boards//files/index.html?",
            "#page": "/boards//files/index.html?old=1",
        }
        for ref, path in cases.items():
            with self.subTest(ref=ref):
                result = normalize_url(ref, self.config, base)
                self.assertEqual(result, self.root + path)
                self.assertEqual(normalize_url(result, self.config), result)
