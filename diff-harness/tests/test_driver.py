import sys
import unittest

from harness.core.driver import BATCH_BYTES, Driver, DriverFault, parse_fields

ECHO = r"""
import sys
sys.stdout.reconfigure(newline="\n")
for line in sys.stdin:
    word = line.split()[0]
    if word == "stop":
        break
    if word == "tables":
        print("4142")
    elif word == "wrong":
        print("error: no such thing")
    else:
        print(line.strip().upper())
    sys.stdout.flush()
"""


class DriverTest(unittest.TestCase):
    def setUp(self):
        self.driver = Driver((sys.executable, "-c", ECHO))
        self.addCleanup(self.driver.close)

    def test_each_request_gets_its_reply_across_batches(self):
        requests = [f"request {number} {'x' * 100}" for number in range(BATCH_BYTES // 20)]
        replies = self.driver.ask_all(requests)
        self.assertEqual(replies, [request.upper() for request in requests])

    def test_a_request_longer_than_a_batch_is_sent_alone(self):
        long = "y" * (3 * BATCH_BYTES)
        self.assertEqual(self.driver.ask_all(["a", long, "b"]), ["A", long.upper(), "B"])

    def test_an_error_names_the_request(self):
        with self.assertRaisesRegex(DriverFault, "no such thing, on: wrong way"):
            self.driver.ask("wrong way")
        self.assertEqual(self.driver.ask("next"), "NEXT")

    def test_a_stopped_driver_is_refused(self):
        with self.assertRaisesRegex(DriverFault, "stopped"):
            self.driver.ask("stop")

    def test_replies_are_read_as_fields_and_bytes(self):
        self.assertEqual(parse_fields("a=1 b=2:3 c="), {"a": "1", "b": "2:3", "c": ""})
        self.assertEqual(self.driver.fields("x=y"), {"X": "Y"})


class SectionTest(unittest.TestCase):
    def test_a_section_is_sent_in_hexadecimal(self):
        driver = Driver((sys.executable, "-c", ECHO.replace('"tables"', '"section"')))
        self.addCleanup(driver.close)
        self.assertEqual(driver.section("arm9"), b"AB")
