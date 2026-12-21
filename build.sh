#!/usr/bin/env bash
# javac-only build for regcheck (no Maven required).
#
#   ./build.sh          compile main sources, build out/regcheck.jar and the benchmark
#   ./build.sh test     also compile and run the JUnit 5 test suite
#
# Requirements: JDK 25 or newer (JAVA_HOME or javac/jar on PATH; compiled with --release 25).
# The tests need the JUnit console launcher jar; point JUNIT_JAR at it or place it in
# ./lib/junit-platform-console-standalone-*.jar. Maven users can simply run "mvn verify".
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

JAVAC="${JAVAC:-javac}"
JAR="${JAR:-jar}"
OUT="$ROOT/out"
CLASSES="$OUT/classes"
TEST_CLASSES="$OUT/test-classes"
BENCH_CLASSES="$OUT/bench-classes"

rm -rf "$CLASSES" "$BENCH_CLASSES"
mkdir -p "$CLASSES" "$BENCH_CLASSES"

find src/main/java -name '*.java' > "$OUT/sources.txt"
"$JAVAC" --release 25 -encoding UTF-8 -d "$CLASSES" @"$OUT/sources.txt"
"$JAR" --create --file "$OUT/regcheck.jar" --main-class com.regcheck.Main -C "$CLASSES" .
echo "Built $OUT/regcheck.jar"

# Benchmark harness (optional at runtime; compiled here so it cannot drift).
"$JAVAC" --release 25 -encoding UTF-8 -cp "$CLASSES" -d "$BENCH_CLASSES" benchmarks/Benchmark.java
echo "Built benchmark classes in $BENCH_CLASSES"

if [ "${1:-}" != "test" ]; then
  exit 0
fi

JUNIT_JAR="${JUNIT_JAR:-}"
if [ -z "$JUNIT_JAR" ]; then
  for candidate in "$ROOT"/lib/junit-platform-console-standalone-*.jar; do
    if [ -f "$candidate" ]; then
      JUNIT_JAR="$candidate"
      break
    fi
  done
fi
if [ -z "$JUNIT_JAR" ] || [ ! -f "$JUNIT_JAR" ]; then
  echo "JUnit console launcher jar not found." >&2
  echo "Set JUNIT_JAR=/path/to/junit-platform-console-standalone-1.14.5.jar or use 'mvn verify'." >&2
  exit 2
fi

rm -rf "$TEST_CLASSES"
mkdir -p "$TEST_CLASSES"
find src/test/java -name '*.java' > "$OUT/test-sources.txt"
"$JAVAC" --release 25 -encoding UTF-8 -cp "$CLASSES:$JUNIT_JAR" -d "$TEST_CLASSES" @"$OUT/test-sources.txt"
"$JAR" --create --file "$OUT/regcheck-tests.jar" -C "$TEST_CLASSES" .

exec java -jar "$JUNIT_JAR" execute \
  --class-path "$CLASSES:$TEST_CLASSES" \
  --scan-class-path \
  --details summary \
  --disable-banner
