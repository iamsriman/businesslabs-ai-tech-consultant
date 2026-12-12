import io
import socket
import unittest
from http.client import HTTPResponse
from unittest.mock import patch
from urllib.error import URLError

from caption_screenshot import MAX_BYTES, TIMEOUT, download


class FakeSocket:
    def __init__(self, payload):
        self.payload = payload

    def makefile(self, mode):
        return io.BytesIO(self.payload)


def response_for(body, extra_headers=b""):
    response = HTTPResponse(FakeSocket(
        b"HTTP/1.1 200 OK\r\nContent-Type: image/png\r\n" + extra_headers + b"\r\n" + body
    ))
    response.begin()
    return response


class DownloadTests(unittest.TestCase):
    @patch("caption_screenshot.urlopen")
    def test_stream_closes_after_final_chunk(self, open_url):
        response = response_for(b"image", b"Content-Length: 5\r\n")
        open_url.return_value = response
        self.assertEqual(download("https://example.test/image.png"), (b"image", "image/png"))
        self.assertTrue(response.isclosed())
        self.assertEqual(open_url.call_args.kwargs["timeout"], TIMEOUT)

    @patch("caption_screenshot.urlopen")
    def test_stream_size_limit_without_content_length(self, open_url):
        open_url.return_value = response_for(b"x" * (MAX_BYTES + 1))
        with self.assertRaisesRegex(ValueError, "size limit"):
            download("https://example.test/image.png")

    @patch("caption_screenshot.urlopen", side_effect=URLError(socket.timeout("timed out")))
    def test_connection_timeout_is_reported(self, open_url):
        with self.assertRaises(URLError):
            download("https://example.test/image.png")


if __name__ == "__main__":
    unittest.main()
