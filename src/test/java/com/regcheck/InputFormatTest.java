package com.regcheck;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.regcheck.model.InputException;
import com.regcheck.model.ValidationResult;
import com.regcheck.validator.Validator;
import java.nio.file.Path;
import java.util.List;
import org.junit.jupiter.api.Test;

/** JSON input support and input error tests. */
class InputFormatTest extends RegcheckTestCase {

    @Test
    void test_json_datasets_are_supported() {
        List<Object> trades = List.of(
                map(
                        "trade_id", "TR-JSON-1",
                        "trade_date", "2026-01-05",
                        "portfolio", "RATES-KRW",
                        "instrument_type", "IRS",
                        "currency", "KRW",
                        "notional_amount", "1000000.00",
                        "net_amount", 100.5,
                        "counterparty_id", "CP-001",
                        "status", "ACTIVE"));
        List<Object> summary = List.of(
                map(
                        "portfolio", "RATES-KRW",
                        "currency", "KRW",
                        "trade_count", 1,
                        "total_notional", "1000000.00",
                        "total_net_amount", "100.50"));
        ValidationResult result = Validator.validate(
                writeJson("trades.json", trades).toString(),
                writeJson("summary.json", summary).toString());
        assertEquals("PASS", result.status());
        assertEquals("json", result.datasets().get(0).format());
        assertEquals("json", result.datasets().get(1).format());
    }

    @Test
    void test_json_invalid_values_are_still_validated() {
        Path tradesPath = writeJson("trades.json", List.of(tradeRow("notional_amount", "oops")));
        Path summaryPath = writeJson("summary.json", List.of(summaryRow("total_notional", "1.00")));
        ValidationResult result = Validator.validate(tradesPath.toString(), summaryPath.toString());
        assertTrue(rules(result).contains("TYPE_INVALID_DECIMAL"));
    }

    @Test
    void test_json_must_be_array_of_objects() {
        Path badObject = writeJson("bad1.json", map("trade_id", "TR-1"));
        Path summary = writeJson("summary.json", List.of(summaryRow()));
        assertThrows(InputException.class,
                () -> Validator.validate(badObject.toString(), summary.toString()));

        Path badItems = writeJson("bad2.json", List.of("not", "objects"));
        assertThrows(InputException.class,
                () -> Validator.validate(badItems.toString(), summary.toString()));
    }

    @Test
    void test_invalid_json_syntax_raises_input_error() {
        Path bad = writeRaw("trades.json", "{not valid json");
        Path summary = writeJson("summary.json", List.of(summaryRow()));
        assertThrows(InputException.class,
                () -> Validator.validate(bad.toString(), summary.toString()));
    }

    @Test
    void test_unsupported_extension_raises_input_error() {
        Path trades = writeRaw("trades.txt", "trade_id\nTR-1\n");
        Path summary = writeCsv("summary.csv", SUMMARY_HEADER, List.of(summaryRow()));
        assertThrows(InputException.class,
                () -> Validator.validate(trades.toString(), summary.toString()));
    }

    @Test
    void test_missing_file_raises_input_error() {
        Path summary = writeCsv("summary.csv", SUMMARY_HEADER, List.of(summaryRow()));
        assertThrows(InputException.class,
                () -> Validator.validate(tmp.resolve("does_not_exist.csv").toString(),
                        summary.toString()));
    }

    @Test
    void test_csv_without_header_raises_input_error() {
        Path empty = writeRaw("empty.csv", "");
        Path summary = writeCsv("summary.csv", SUMMARY_HEADER, List.of(summaryRow()));
        assertThrows(InputException.class,
                () -> Validator.validate(empty.toString(), summary.toString()));
    }
}
