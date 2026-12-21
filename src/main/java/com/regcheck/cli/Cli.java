package com.regcheck.cli;

import com.regcheck.RegCheck;
import com.regcheck.config.ConfigLoader;
import com.regcheck.model.ConfigException;
import com.regcheck.model.InputException;
import com.regcheck.model.ValidationConfig;
import com.regcheck.model.ValidationResult;
import com.regcheck.report.ReportVerification;
import com.regcheck.report.Reports;
import com.regcheck.util.PosixPath;
import com.regcheck.validator.Validator;

import java.io.IOException;
import java.io.PrintStream;
import java.math.BigDecimal;
import java.nio.file.Path;
import java.time.Instant;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.OffsetDateTime;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.time.format.ResolverStyle;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * Command-line interface for regcheck.
 *
 * <p>Usage:
 * <pre>
 *   ./regcheck --trades sample_data/trades.csv --summary sample_data/summary.csv \
 *       --out-dir out/ [--config profile.json]
 *   ./regcheck --verify-report out/audit_report.json
 * </pre>
 *
 * <p>Exit codes:
 * <ul>
 *   <li>0 - validation passed (PASS, or PASS_WITH_WARNINGS unless --fail-on-warning);
 *       or --verify-report confirmed the report integrity hash</li>
 *   <li>1 - validation failed (ERROR-level findings, or warnings with
 *       --fail-on-warning); or --verify-report detected a tampered/invalid report</li>
 *   <li>2 - usage or input error (file missing, unreadable, invalid configuration)</li>
 * </ul>
 *
 * <p>Aliases: {@code --input} = {@code --trades}, {@code --recon} = {@code --summary},
 * {@code --output} = {@code --out-dir}.
 */
public final class Cli {

    public static final int EXIT_OK = 0;
    public static final int EXIT_VALIDATION_FAILED = 1;
    public static final int EXIT_USAGE_ERROR = 2;

    private static final DateTimeFormatter ISO_DATE =
            DateTimeFormatter.ofPattern("uuuu-MM-dd").withResolverStyle(ResolverStyle.STRICT);

    private Cli() {
    }

    /** Parsed command-line options. */
    static final class Options {
        String trades;
        String summary;
        String outDir = "out";
        String config;
        String verifyReport;
        LocalDate dateFrom;
        LocalDate dateTo;
        BigDecimal minNotional;
        BigDecimal maxNotional;
        BigDecimal maxAbsNet;
        BigDecimal tolerance;
        Integer maxDecimalPlaces;
        Set<String> allowedCurrencies;
        Set<String> allowedInstruments;
        Set<String> allowedStatuses;
        Set<String> excludedStatuses;
        boolean failOnWarning;
        Instant timestamp;
        boolean quiet;
        boolean helpRequested;
        boolean versionRequested;
    }

    private static final class UsageException extends RuntimeException {
        private static final long serialVersionUID = 1L;

        UsageException(String message) {
            super(message);
        }
    }

    public static int run(String[] argv, PrintStream out, PrintStream err) {
        Options options;
        try {
            options = parseArgs(argv);
        } catch (UsageException ex) {
            err.println("regcheck: error: " + ex.getMessage());
            return EXIT_USAGE_ERROR;
        }

        if (options.helpRequested) {
            printHelp(out);
            return EXIT_OK;
        }
        if (options.versionRequested) {
            out.println("regcheck " + RegCheck.VERSION);
            return EXIT_OK;
        }

        if (options.verifyReport != null) {
            ReportVerification verification;
            try {
                verification = Reports.verifyReportFile(options.verifyReport, true);
            } catch (InputException ex) {
                err.println("regcheck: error: " + ex.getMessage());
                return EXIT_USAGE_ERROR;
            }
            if (!options.quiet) {
                printVerification(verification, out);
            }
            return verification.valid() ? EXIT_OK : EXIT_VALIDATION_FAILED;
        }

        if (options.trades == null || options.summary == null) {
            err.println("regcheck: error: --trades and --summary are required "
                    + "unless --verify-report is used");
            return EXIT_USAGE_ERROR;
        }

        ValidationConfig config;
        try {
            config = resolveConfig(options);
        } catch (ConfigException ex) {
            err.println("regcheck: error: invalid configuration: " + ex.getMessage());
            return EXIT_USAGE_ERROR;
        }

        ValidationResult result;
        try {
            result = Validator.validate(options.trades, options.summary, config);
        } catch (InputException ex) {
            err.println("regcheck: error: " + ex.getMessage());
            return EXIT_USAGE_ERROR;
        }

        Map<String, Object> report = Reports.buildReport(result, options.timestamp);
        Map<String, Path> paths;
        try {
            paths = Reports.writeReports(report, options.outDir);
        } catch (IOException ex) {
            err.println("regcheck: error: cannot write reports: " + ex.getMessage());
            return EXIT_USAGE_ERROR;
        }

        if (!options.quiet) {
            printSummary(report, paths, out);
        }

        Object status = report.get("overall_status");
        if ("FAIL".equals(status)) {
            return EXIT_VALIDATION_FAILED;
        }
        if ("PASS_WITH_WARNINGS".equals(status) && options.failOnWarning) {
            return EXIT_VALIDATION_FAILED;
        }
        return EXIT_OK;
    }

    // ------------------------------------------------------------------
    // Argument parsing
    // ------------------------------------------------------------------

    private static Options parseArgs(String[] argv) {
        Options options = new Options();
        int i = 0;
        while (i < argv.length) {
            String arg = argv[i++];
            if (arg == null) {
                continue;
            }
            String name = arg;
            String inlineValue = null;
            if (arg.startsWith("--")) {
                int eq = arg.indexOf('=');
                if (eq > 0) {
                    name = arg.substring(0, eq);
                    inlineValue = arg.substring(eq + 1);
                }
            }

            switch (name) {
                case "-h":
                case "--help":
                    options.helpRequested = true;
                    return options;
                case "--version":
                    options.versionRequested = true;
                    return options;
                case "--fail-on-warning":
                    options.failOnWarning = true;
                    break;
                case "--quiet":
                    options.quiet = true;
                    break;
                case "--trades":
                case "--input": {
                    String value = valueFor(name, inlineValue, argv, i);
                    if (inlineValue == null) {
                        i++;
                    }
                    options.trades = value;
                    break;
                }
                case "--summary":
                case "--recon": {
                    String value = valueFor(name, inlineValue, argv, i);
                    if (inlineValue == null) {
                        i++;
                    }
                    options.summary = value;
                    break;
                }
                case "--out-dir":
                case "--output": {
                    String value = valueFor(name, inlineValue, argv, i);
                    if (inlineValue == null) {
                        i++;
                    }
                    options.outDir = value;
                    break;
                }
                case "--config": {
                    String value = valueFor(name, inlineValue, argv, i);
                    if (inlineValue == null) {
                        i++;
                    }
                    options.config = value;
                    break;
                }
                case "--verify-report": {
                    String value = valueFor(name, inlineValue, argv, i);
                    if (inlineValue == null) {
                        i++;
                    }
                    options.verifyReport = value;
                    break;
                }
                case "--date-from": {
                    String value = valueFor(name, inlineValue, argv, i);
                    if (inlineValue == null) {
                        i++;
                    }
                    options.dateFrom = dateArg(name, value);
                    break;
                }
                case "--date-to": {
                    String value = valueFor(name, inlineValue, argv, i);
                    if (inlineValue == null) {
                        i++;
                    }
                    options.dateTo = dateArg(name, value);
                    break;
                }
                case "--min-notional": {
                    String value = valueFor(name, inlineValue, argv, i);
                    if (inlineValue == null) {
                        i++;
                    }
                    options.minNotional = decimalArg(name, value);
                    break;
                }
                case "--max-notional": {
                    String value = valueFor(name, inlineValue, argv, i);
                    if (inlineValue == null) {
                        i++;
                    }
                    options.maxNotional = decimalArg(name, value);
                    break;
                }
                case "--max-abs-net": {
                    String value = valueFor(name, inlineValue, argv, i);
                    if (inlineValue == null) {
                        i++;
                    }
                    options.maxAbsNet = decimalArg(name, value);
                    break;
                }
                case "--tolerance": {
                    String value = valueFor(name, inlineValue, argv, i);
                    if (inlineValue == null) {
                        i++;
                    }
                    options.tolerance = decimalArg(name, value);
                    break;
                }
                case "--max-decimal-places": {
                    String value = valueFor(name, inlineValue, argv, i);
                    if (inlineValue == null) {
                        i++;
                    }
                    options.maxDecimalPlaces = nonNegativeIntArg(name, value);
                    break;
                }
                case "--allowed-currencies": {
                    String value = valueFor(name, inlineValue, argv, i);
                    if (inlineValue == null) {
                        i++;
                    }
                    options.allowedCurrencies = codeListArg(name, value, true, false);
                    break;
                }
                case "--allowed-instruments": {
                    String value = valueFor(name, inlineValue, argv, i);
                    if (inlineValue == null) {
                        i++;
                    }
                    options.allowedInstruments = codeListArg(name, value, false, false);
                    break;
                }
                case "--allowed-statuses": {
                    String value = valueFor(name, inlineValue, argv, i);
                    if (inlineValue == null) {
                        i++;
                    }
                    options.allowedStatuses = codeListArg(name, value, false, false);
                    break;
                }
                case "--excluded-statuses": {
                    String value = valueFor(name, inlineValue, argv, i);
                    if (inlineValue == null) {
                        i++;
                    }
                    options.excludedStatuses = codeListArg(name, value, false, true);
                    break;
                }
                case "--timestamp": {
                    String value = valueFor(name, inlineValue, argv, i);
                    if (inlineValue == null) {
                        i++;
                    }
                    options.timestamp = timestampArg(value);
                    break;
                }
                default:
                    throw new UsageException("unrecognized arguments: " + arg);
            }
        }
        return options;
    }

    private static String valueFor(String name, String inlineValue, String[] argv, int nextIndex) {
        if (inlineValue != null) {
            return inlineValue;
        }
        if (nextIndex >= argv.length) {
            throw new UsageException("argument " + name + ": expected one argument");
        }
        return argv[nextIndex];
    }

    private static LocalDate dateArg(String name, String text) {
        String trimmed = text.strip();
        if (!trimmed.matches("^[0-9]{4}-[0-9]{2}-[0-9]{2}$")) {
            throw new UsageException(name + " must be an ISO date (YYYY-MM-DD), got '" + text + "'");
        }
        try {
            return LocalDate.parse(trimmed, ISO_DATE);
        } catch (DateTimeParseException ex) {
            throw new UsageException(name + " must be an ISO date (YYYY-MM-DD), got '" + text + "'");
        }
    }

    private static BigDecimal decimalArg(String name, String text) {
        String trimmed = text.strip();
        if (trimmed.isEmpty() || trimmed.matches("^[+-]?(?i:nan|snan|inf|infinity)$")) {
            throw new UsageException(name + " must be a decimal number, got '" + text + "'");
        }
        try {
            return new BigDecimal(trimmed);
        } catch (NumberFormatException ex) {
            throw new UsageException(name + " must be a decimal number, got '" + text + "'");
        }
    }

    private static int nonNegativeIntArg(String name, String text) {
        String trimmed = text.strip();
        if (!trimmed.matches("^[+-]?[0-9]+$")) {
            throw new UsageException(name + " must be an integer, got '" + text + "'");
        }
        int value;
        try {
            value = Integer.parseInt(trimmed);
        } catch (NumberFormatException ex) {
            throw new UsageException(name + " must be an integer, got '" + text + "'");
        }
        if (value < 0) {
            throw new UsageException(name + " must not be negative");
        }
        return value;
    }

    private static Set<String> codeListArg(
            String name, String text, boolean uppercase, boolean allowEmpty) {
        Set<String> items = new LinkedHashSet<>();
        for (String part : text.split(",", -1)) {
            String token = part.strip();
            if (!token.isEmpty()) {
                items.add(uppercase ? token.toUpperCase(Locale.ROOT) : token);
            }
        }
        if (items.isEmpty() && !allowEmpty) {
            throw new UsageException(name + " must not be empty");
        }
        return items;
    }

    private static Instant timestampArg(String text) {
        String candidate = text.strip();
        try {
            if (candidate.endsWith("Z") || candidate.endsWith("z")) {
                return Instant.parse(candidate.substring(0, candidate.length() - 1) + "Z");
            }
            if (candidate.contains("T") || candidate.contains(" ")) {
                String normalized = candidate.replace(' ', 'T');
                try {
                    return OffsetDateTime.parse(normalized, DateTimeFormatter.ISO_OFFSET_DATE_TIME)
                            .toInstant();
                } catch (DateTimeParseException ignored) {
                    return LocalDateTime.parse(normalized, DateTimeFormatter.ISO_LOCAL_DATE_TIME)
                            .toInstant(java.time.ZoneOffset.UTC);
                }
            }
            return LocalDate.parse(candidate, ISO_DATE).atStartOfDay().toInstant(java.time.ZoneOffset.UTC);
        } catch (DateTimeParseException ex) {
            throw new UsageException("--timestamp must be ISO-8601, got '" + text + "'");
        }
    }

    private static ValidationConfig resolveConfig(Options options) {
        ValidationConfig base = options.config != null
                ? ConfigLoader.loadConfigFile(options.config)
                : new ValidationConfig();

        boolean anyOverride = options.dateFrom != null
                || options.dateTo != null
                || options.minNotional != null
                || options.maxNotional != null
                || options.maxAbsNet != null
                || options.allowedCurrencies != null
                || options.allowedInstruments != null
                || options.allowedStatuses != null
                || options.excludedStatuses != null
                || options.tolerance != null
                || options.maxDecimalPlaces != null;
        if (!anyOverride) {
            return base;
        }
        return new ValidationConfig(
                options.dateFrom != null ? options.dateFrom : base.dateFrom(),
                options.dateTo != null ? options.dateTo : base.dateTo(),
                options.minNotional != null ? options.minNotional : base.minNotional(),
                options.maxNotional != null ? options.maxNotional : base.maxNotional(),
                options.maxAbsNet != null ? options.maxAbsNet : base.maxAbsNetAmount(),
                options.allowedCurrencies != null
                        ? options.allowedCurrencies : base.allowedCurrencies(),
                options.allowedInstruments != null
                        ? options.allowedInstruments : base.allowedInstruments(),
                options.allowedStatuses != null
                        ? options.allowedStatuses : base.allowedStatuses(),
                options.excludedStatuses != null
                        ? options.excludedStatuses : base.excludedStatuses(),
                options.tolerance != null
                        ? options.tolerance : base.reconciliationTolerance(),
                options.maxDecimalPlaces != null
                        ? options.maxDecimalPlaces : base.maxDecimalPlaces());
    }

    // ------------------------------------------------------------------
    // Console output
    // ------------------------------------------------------------------

    @SuppressWarnings("unchecked")
    private static Map<String, Object> asMap(Object value) {
        return (Map<String, Object>) value;
    }

    @SuppressWarnings("unchecked")
    private static List<Object> asList(Object value) {
        return (List<Object>) value;
    }

    private static void printSummary(
            Map<String, Object> report, Map<String, Path> paths, PrintStream out) {
        Map<String, Object> counts = asMap(report.get("counts"));
        Map<String, Object> tool = asMap(report.get("tool"));
        out.println(tool.get("name") + " " + tool.get("version")
                + " - regulatory reporting data quality check");
        out.println("Overall status: " + report.get("overall_status")
                + " (errors: " + counts.get("errors") + ", warnings: " + counts.get("warnings") + ")");

        out.println();
        out.println("Inputs");
        List<Object> inputs = asList(report.get("inputs"));
        List<Object> findings = asList(report.get("findings"));
        for (String dataset : List.of("trades", "summary")) {
            Map<String, Object> item = null;
            for (Object inputObj : inputs) {
                Map<String, Object> candidate = asMap(inputObj);
                if (dataset.equals(candidate.get("dataset"))) {
                    item = candidate;
                    break;
                }
            }
            if (item == null) {
                continue;
            }
            int dsErrors = 0;
            int dsWarnings = 0;
            for (Object findingObj : findings) {
                Map<String, Object> finding = asMap(findingObj);
                if (!dataset.equals(finding.get("dataset"))) {
                    continue;
                }
                if ("ERROR".equals(finding.get("severity"))) {
                    dsErrors++;
                }
                if ("WARNING".equals(finding.get("severity"))) {
                    dsWarnings++;
                }
            }
            String sha = (String) item.get("sha256");
            out.printf(Locale.ROOT,
                    "  %-8s rows=%-5d errors=%-3d warnings=%-3d sha256=%s...%n",
                    dataset,
                    ((Number) item.get("row_count")).intValue(),
                    dsErrors,
                    dsWarnings,
                    sha.substring(0, 16));
        }

        Map<String, Object> recon = asMap(report.get("reconciliation"));
        Map<String, Object> totals = asMap(recon.get("totals"));
        int totalGroups = asList(recon.get("groups")).size();
        out.printf(Locale.ROOT,
                "  reconciliation: %s/%d groups matched (status: %s, tolerance: %s)%n",
                totals.get("matched_groups"),
                totalGroups,
                recon.get("status"),
                recon.get("tolerance"));

        if (!findings.isEmpty()) {
            out.println();
            out.println("Findings");
            int printedLimit = 10;
            for (int idx = 0; idx < Math.min(findings.size(), printedLimit); idx++) {
                Map<String, Object> finding = asMap(findings.get(idx));
                String location = String.valueOf(finding.get("dataset"));
                if (finding.get("row") != null) {
                    location += " row " + finding.get("row");
                }
                Object field = finding.get("field");
                if (field instanceof String fieldStr && !fieldStr.isEmpty()) {
                    location += " [" + fieldStr + "]";
                }
                out.println("  [" + finding.get("severity") + "] " + finding.get("rule")
                        + " (" + location + "): " + finding.get("message"));
            }
            if (findings.size() > printedLimit) {
                out.println("  ... and " + (findings.size() - printedLimit)
                        + " more (see audit report)");
            }
        }

        out.println();
        out.println("Reports");
        out.println("  " + PosixPath.of(paths.get("markdown")));
        out.println("  " + PosixPath.of(paths.get("json")));
        out.println("  report_sha256: " + report.get(Reports.REPORT_HASH_FIELD));
    }

    private static void printVerification(ReportVerification verification, PrintStream out) {
        out.println("regcheck " + RegCheck.VERSION + " - report integrity verification");
        out.println("Report: " + verification.path());
        if (verification.tool() != null) {
            out.println("Tool: " + verification.tool()
                    + " (report schema v"
                    + (verification.schemaVersion() != null ? verification.schemaVersion() : "?")
                    + ")");
        }
        if (verification.overallStatus() != null) {
            out.println("Reported overall status: " + verification.overallStatus());
        }
        out.println("Stored report_sha256:   "
                + (verification.storedSha256() != null ? verification.storedSha256() : "<missing>"));
        out.println("Computed report_sha256: "
                + (verification.computedSha256() != null && !verification.computedSha256().isEmpty()
                        ? verification.computedSha256() : "<unavailable>"));
        if (verification.valid()) {
            out.println("Integrity: VALID - report payload matches its SHA-256 integrity hash");
        } else {
            out.println("Integrity: INVALID - " + verification.reason());
        }

        if (!verification.inputs().isEmpty()) {
            out.println();
            out.println("Input fingerprint cross-check "
                    + "(informational; does not change report_sha256 validity):");
            for (var check : verification.inputs()) {
                String expected = check.expectedSha256();
                String prefix = expected.length() > 16 ? expected.substring(0, 16) : expected;
                out.printf(Locale.ROOT,
                        "  %-8s %-8s sha256=%s... path=%s%n",
                        check.dataset(),
                        check.status(),
                        prefix,
                        check.path());
            }
        }
    }

    private static void printHelp(PrintStream out) {
        out.println("usage: regcheck [--trades PATH] [--summary PATH] [--out-dir DIR]");
        out.println("                [--config PATH] [--verify-report PATH] [--fail-on-warning]");
        out.println("                [--timestamp ISO-8601] [--quiet] [--version]");
        out.println();
        out.println("Validate regulatory reporting datasets (trades ledger and summary report),");
        out.println("write an audit-trail report, and verify report integrity.");
        out.println();
        out.println("options:");
        out.println("  --trades PATH            Trade-level ledger dataset (CSV or JSON); alias --input");
        out.println("  --summary PATH           Aggregated summary dataset (CSV or JSON); alias --recon");
        out.println("  --out-dir DIR            Directory for audit_report.md and audit_report.json "
                + "(default: out); alias --output");
        out.println("  --config PATH            JSON configuration profile");
        out.println("  --verify-report PATH     Verify report_sha256 of an audit_report.json");
        out.println("  --date-from YYYY-MM-DD   Earliest allowed trade_date (default: 2020-01-01)");
        out.println("  --date-to YYYY-MM-DD     Latest allowed trade_date (default: 2030-12-31)");
        out.println("  --min-notional DECIMAL   Minimum allowed notional_amount (default: 0.01)");
        out.println("  --max-notional DECIMAL   Maximum allowed notional_amount (default: 10000000000)");
        out.println("  --max-abs-net DECIMAL    Maximum allowed absolute net_amount (default: 1000000000)");
        out.println("  --tolerance DECIMAL      Reconciliation tolerance (default: 0.01)");
        out.println("  --max-decimal-places INT Maximum decimal places before AMOUNT_PRECISION "
                + "(default: 2)");
        out.println("  --allowed-currencies CSV Comma-separated allowed currency codes");
        out.println("  --allowed-instruments CSV Comma-separated allowed instrument types");
        out.println("  --allowed-statuses CSV   Comma-separated allowed trade statuses");
        out.println("  --excluded-statuses CSV  Statuses excluded from reconciliation aggregation");
        out.println("  --fail-on-warning        Exit 1 when only WARNING-level findings are present");
        out.println("  --timestamp ISO-8601     Override the report timestamp (UTC)");
        out.println("  --quiet                  Suppress the console summary");
        out.println("  --version                Show the program version and exit");
        out.println("  -h, --help               Show this help message and exit");
    }

    /** Process entry point with the default console streams. */
    public static int main(String[] argv) {
        return run(argv, System.out, System.err);
    }
}
