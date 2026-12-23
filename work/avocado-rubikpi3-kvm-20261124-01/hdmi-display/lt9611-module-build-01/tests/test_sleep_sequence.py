#!/usr/bin/env python3
"""Compile and exercise the actual sleep/wake C bodies, without kernel or I2C.

The regmap substitute records calls at the hardware boundary. It deliberately
models neither I2C failure nor chip state; these tests cannot prove HDMI output.
Run with python3 -I and an explicit source path.
"""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
import json

PREFIX = r'''
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define ARRAY_SIZE(x) (sizeof(x) / sizeof((x)[0]))
struct reg_sequence { unsigned int reg, def, delay_us; };
struct regmap { struct reg_sequence writes[128]; unsigned int count; };
struct i2c_client { unsigned short addr; };
struct drm_bridge { unsigned int unused; };
struct drm_atomic_state { unsigned int unused; };
struct drm_atomic_commit; /* Qualcomm callback argument; not dereferenced here. */
struct lt9611 {
    struct regmap *regmap;
    struct i2c_client *client;
    struct drm_bridge bridge;
    bool sleep;
};
static struct lt9611 *bridge_to_lt9611(struct drm_bridge *bridge)
{
    return (struct lt9611 *)((char *)bridge - offsetof(struct lt9611, bridge));
}
static int regmap_multi_reg_write(struct regmap *map,
                                 const struct reg_sequence *seq, int count)
{
    if (count < 0 || map->count + (unsigned int)count > ARRAY_SIZE(map->writes))
        abort();
    for (int i = 0; i < count; ++i)
        map->writes[map->count++] = seq[i];
    return 0;
}
'''

MAIN = r'''
int main(int argc, char **argv)
{
    if (argc != 4) return 2;
    struct regmap map = {0};
    struct i2c_client client = {.addr = strtoul(argv[1], NULL, 0)};
    struct lt9611 chip = {.regmap = &map, .client = &client, .sleep = false};
    unsigned int count = strtoul(argv[3], NULL, 0);
    if (count > 4) return 2;
    if (!strcmp(argv[2], "sleep")) {
        lt9611_sleep_setup(&chip);
    } else if (!strcmp(argv[2], "wake")) {
        chip.sleep = count != 0;
        lt9611_bridge_atomic_pre_enable(&chip.bridge, NULL);
    } else if (!strcmp(argv[2], "cycle")) {
        for (unsigned int i = 0; i < count; ++i) {
            lt9611_sleep_setup(&chip);
            lt9611_bridge_atomic_pre_enable(&chip.bridge, NULL);
        }
    } else {
        return 2;
    }
    printf("{\"sleep\":%s,\"writes\":[", chip.sleep ? "true" : "false");
    for (unsigned int i = 0; i < map.count; ++i)
        printf("%s[%u,%u,%u]", i ? "," : "", map.writes[i].reg,
               map.writes[i].def, map.writes[i].delay_us);
    puts("]}");
    return 0;
}
'''

# Literal expectations: low address must retain shutdown, but never overwrite
# address selection. High address must keep the previous ordered transactions.
LOW_SLEEP = [[0x8024, 0x76, 0], [0x8102, 0x48, 0], [0x8123, 0x80, 0],
             [0x8130, 0x00, 0], [0x8011, 0x0a, 0]]
HIGH_SLEEP = [[0x8024, 0x76, 0], [0x8023, 0x01, 0], [0x8157, 0x03, 0],
              [0x8149, 0x0b, 0], [0x8102, 0x48, 0], [0x8123, 0x80, 0],
              [0x8130, 0x00, 0], [0x8011, 0x0a, 0]]
WAKE = [[0x8102, 0x12, 0], [0x8123, 0x40, 0],
        [0x8130, 0xea, 0], [0x8011, 0xfa, 0]]


def extract_function(source, name):
    """Extract a known audited function; braces in comments are not supported."""
    signature = re.search(r"^static void " + re.escape(name) + r"\(", source, re.M)
    if signature is None:
        raise ValueError("Missing function: " + name)
    start = source.index("{", signature.end())
    depth = 0
    for index in range(start, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[signature.start():index + 1]
    raise ValueError("Unterminated function: " + name)


class DriverSequenceTests(unittest.TestCase):
    binary = None

    def run_driver(self, addr, mode, count=1):
        result = subprocess.run([str(self.binary), hex(addr), mode, str(count)],
                                check=True, capture_output=True, text=True)
        return json.loads(result.stdout)

    def test_low_address_skips_override_but_keeps_shutdown(self):
        self.assertEqual(self.run_driver(0x39, "sleep"),
                         {"sleep": True, "writes": LOW_SLEEP})

    def test_high_address_retains_original_sleep_sequence(self):
        self.assertEqual(self.run_driver(0x3b, "sleep"),
                         {"sleep": True, "writes": HIGH_SLEEP})

    def test_sleeping_wake_preserves_four_writes_and_clears_flag(self):
        self.assertEqual(self.run_driver(0x39, "wake"),
                         {"sleep": False, "writes": WAKE})

    def test_awake_pre_enable_does_not_write_registers(self):
        self.assertEqual(self.run_driver(0x39, "wake", 0),
                         {"sleep": False, "writes": []})

    def test_low_address_repeated_cycles_never_override_address(self):
        self.assertEqual(self.run_driver(0x39, "cycle", 2),
                         {"sleep": False, "writes": (LOW_SLEEP + WAKE) * 2})

    def test_high_address_cycle_preserves_sleep_and_wake_order(self):
        self.assertEqual(self.run_driver(0x3b, "cycle"),
                         {"sleep": False, "writes": HIGH_SLEEP + WAKE})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--cc", default="cc")
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    source = args.source.read_text()
    defines = "\n".join(re.findall(r"^#define LT9611_ADDR_LOW\s+0x[0-9a-fA-F]+\s*$",
                                    source, re.M))
    functions = "\n".join(extract_function(source, name) for name in
                          ["lt9611_sleep_setup", "lt9611_bridge_atomic_pre_enable"])
    with tempfile.TemporaryDirectory(prefix="lt9611-offline-test-") as tmp:
        src, binary = Path(tmp) / "test.c", Path(tmp) / "test"
        src.write_text(PREFIX + "\n" + defines + "\n" + functions + "\n" + MAIN)
        command = [args.cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                   "-Wno-unused-parameter", "-Wno-missing-field-initializers",
                   "-O1", "-g"]
        if args.sanitize:
            command += ["-fsanitize=address,undefined", "-fno-omit-frame-pointer"]
        subprocess.run(command + [str(src), "-o", str(binary)], check=True)
        DriverSequenceTests.binary = binary
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(DriverSequenceTests)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
