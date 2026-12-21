package com.regcheck.model;

import java.math.BigDecimal;
import java.math.BigInteger;
import java.time.LocalDate;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.TreeSet;

/**
 * Thresholds and allow-lists that drive validation.
 *
 * <p>Immutable. {@link #fromDict(Map)} builds a configuration from a partial
 * JSON-style mapping (same flat keys as the report's {@code parameters} block);
 * omitted keys keep their defaults, so {@code {}} yields the exact default
 * configuration.
 */
public final class ValidationConfig {

    public static final LocalDate DEFAULT_DATE_FROM = LocalDate.of(2020, 1, 1);
    public static final LocalDate DEFAULT_DATE_TO = LocalDate.of(2030, 12, 31);
    public static final BigDecimal DEFAULT_MIN_NOTIONAL = new BigDecimal("0.01");
    public static final BigDecimal DEFAULT_MAX_NOTIONAL = new BigDecimal("10000000000");
    public static final BigDecimal DEFAULT_MAX_ABS_NET_AMOUNT = new BigDecimal("1000000000");
    public static final BigDecimal DEFAULT_RECONCILIATION_TOLERANCE = new BigDecimal("0.01");
    public static final int DEFAULT_MAX_DECIMAL_PLACES = 2;

    public static final Set<String> DEFAULT_ALLOWED_CURRENCIES = unmodifiableSet(
            "AUD", "CAD", "CHF", "CNY", "EUR", "GBP", "HKD", "JPY", "KRW", "SGD", "USD");
    public static final Set<String> DEFAULT_ALLOWED_INSTRUMENTS = unmodifiableSet(
            "BOND", "CDS", "EQUITY_SWAP", "FX_FORWARD", "FX_SWAP", "IRS");
    public static final Set<String> DEFAULT_ALLOWED_STATUSES = unmodifiableSet(
            "ACTIVE", "MATURED", "CANCELLED");
    public static final Set<String> DEFAULT_EXCLUDED_STATUSES = unmodifiableSet("CANCELLED");

    /** Configuration keys accepted by {@link #fromDict(Map)} (in report order). */
    public static final List<String> CONFIG_FIELDS = List.of(
            "date_from",
            "date_to",
            "min_notional",
            "max_notional",
            "max_abs_net_amount",
            "allowed_currencies",
            "allowed_instruments",
            "allowed_statuses",
            "excluded_statuses",
            "reconciliation_tolerance",
            "max_decimal_places");

    private final LocalDate dateFrom;
    private final LocalDate dateTo;
    private final BigDecimal minNotional;
    private final BigDecimal maxNotional;
    private final BigDecimal maxAbsNetAmount;
    private final Set<String> allowedCurrencies;
    private final Set<String> allowedInstruments;
    private final Set<String> allowedStatuses;
    private final Set<String> excludedStatuses;
    private final BigDecimal reconciliationTolerance;
    private final int maxDecimalPlaces;

    /** Default configuration. */
    public ValidationConfig() {
        this(
                DEFAULT_DATE_FROM,
                DEFAULT_DATE_TO,
                DEFAULT_MIN_NOTIONAL,
                DEFAULT_MAX_NOTIONAL,
                DEFAULT_MAX_ABS_NET_AMOUNT,
                DEFAULT_ALLOWED_CURRENCIES,
                DEFAULT_ALLOWED_INSTRUMENTS,
                DEFAULT_ALLOWED_STATUSES,
                DEFAULT_EXCLUDED_STATUSES,
                DEFAULT_RECONCILIATION_TOLERANCE,
                DEFAULT_MAX_DECIMAL_PLACES);
    }

    public ValidationConfig(
            LocalDate dateFrom,
            LocalDate dateTo,
            BigDecimal minNotional,
            BigDecimal maxNotional,
            BigDecimal maxAbsNetAmount,
            Set<String> allowedCurrencies,
            Set<String> allowedInstruments,
            Set<String> allowedStatuses,
            Set<String> excludedStatuses,
            BigDecimal reconciliationTolerance,
            int maxDecimalPlaces) {
        if (dateFrom.isAfter(dateTo)) {
            throw new ConfigException("date_from must be on or before date_to");
        }
        if (minNotional.compareTo(maxNotional) > 0) {
            throw new ConfigException("min_notional must not exceed max_notional");
        }
        if (maxAbsNetAmount.signum() < 0) {
            throw new ConfigException("max_abs_net_amount must not be negative");
        }
        if (reconciliationTolerance.signum() < 0) {
            throw new ConfigException("reconciliation_tolerance must not be negative");
        }
        if (maxDecimalPlaces < 0) {
            throw new ConfigException("max_decimal_places must not be negative");
        }
        this.dateFrom = dateFrom;
        this.dateTo = dateTo;
        this.minNotional = minNotional;
        this.maxNotional = maxNotional;
        this.maxAbsNetAmount = maxAbsNetAmount;
        this.allowedCurrencies = Collections.unmodifiableSet(new LinkedHashSet<>(allowedCurrencies));
        this.allowedInstruments = Collections.unmodifiableSet(new LinkedHashSet<>(allowedInstruments));
        this.allowedStatuses = Collections.unmodifiableSet(new LinkedHashSet<>(allowedStatuses));
        this.excludedStatuses = Collections.unmodifiableSet(new LinkedHashSet<>(excludedStatuses));
        this.reconciliationTolerance = reconciliationTolerance;
        this.maxDecimalPlaces = maxDecimalPlaces;
    }

    public LocalDate dateFrom() {
        return dateFrom;
    }

    public LocalDate dateTo() {
        return dateTo;
    }

    public BigDecimal minNotional() {
        return minNotional;
    }

    public BigDecimal maxNotional() {
        return maxNotional;
    }

    public BigDecimal maxAbsNetAmount() {
        return maxAbsNetAmount;
    }

    public Set<String> allowedCurrencies() {
        return allowedCurrencies;
    }

    public Set<String> allowedInstruments() {
        return allowedInstruments;
    }

    public Set<String> allowedStatuses() {
        return allowedStatuses;
    }

    public Set<String> excludedStatuses() {
        return excludedStatuses;
    }

    public BigDecimal reconciliationTolerance() {
        return reconciliationTolerance;
    }

    public int maxDecimalPlaces() {
        return maxDecimalPlaces;
    }

    /** Flat JSON-style view of the configuration (insertion order = report order). */
    public Map<String, Object> toDict() {
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("date_from", dateFrom.toString());
        out.put("date_to", dateTo.toString());
        out.put("min_notional", Decimals.decStr(minNotional));
        out.put("max_notional", Decimals.decStr(maxNotional));
        out.put("max_abs_net_amount", Decimals.decStr(maxAbsNetAmount));
        out.put("allowed_currencies", new ArrayList<>(new TreeSet<>(allowedCurrencies)));
        out.put("allowed_instruments", new ArrayList<>(new TreeSet<>(allowedInstruments)));
        out.put("allowed_statuses", new ArrayList<>(new TreeSet<>(allowedStatuses)));
        out.put("excluded_statuses", new ArrayList<>(new TreeSet<>(excludedStatuses)));
        out.put("reconciliation_tolerance", Decimals.decStr(reconciliationTolerance));
        out.put("max_decimal_places", maxDecimalPlaces);
        return out;
    }

    /** Build a configuration from a partial JSON-style mapping. */
    public static ValidationConfig fromDict(Object rawData) {
        if (!(rawData instanceof Map<?, ?> dataMap)) {
            throw new ConfigException("configuration must be a JSON object");
        }
        Map<String, Object> data = new LinkedHashMap<>();
        for (Map.Entry<?, ?> entry : dataMap.entrySet()) {
            data.put(String.valueOf(entry.getKey()), entry.getValue());
        }
        List<String> unknown = new ArrayList<>();
        for (String key : data.keySet()) {
            if (!CONFIG_FIELDS.contains(key)) {
                unknown.add(key);
            }
        }
        if (!unknown.isEmpty()) {
            Collections.sort(unknown);
            throw new ConfigException("unknown configuration key(s): " + String.join(", ", unknown));
        }

        LocalDate dateFrom = data.containsKey("date_from")
                ? configDate(data.get("date_from"), "date_from") : DEFAULT_DATE_FROM;
        LocalDate dateTo = data.containsKey("date_to")
                ? configDate(data.get("date_to"), "date_to") : DEFAULT_DATE_TO;
        BigDecimal minNotional = data.containsKey("min_notional")
                ? configDecimal(data.get("min_notional"), "min_notional") : DEFAULT_MIN_NOTIONAL;
        BigDecimal maxNotional = data.containsKey("max_notional")
                ? configDecimal(data.get("max_notional"), "max_notional") : DEFAULT_MAX_NOTIONAL;
        BigDecimal maxAbsNetAmount = data.containsKey("max_abs_net_amount")
                ? configDecimal(data.get("max_abs_net_amount"), "max_abs_net_amount")
                : DEFAULT_MAX_ABS_NET_AMOUNT;
        BigDecimal tolerance = data.containsKey("reconciliation_tolerance")
                ? configDecimal(data.get("reconciliation_tolerance"), "reconciliation_tolerance")
                : DEFAULT_RECONCILIATION_TOLERANCE;
        Set<String> allowedCurrencies = data.containsKey("allowed_currencies")
                ? configCodes(data.get("allowed_currencies"), "allowed_currencies", false)
                : DEFAULT_ALLOWED_CURRENCIES;
        Set<String> allowedInstruments = data.containsKey("allowed_instruments")
                ? configCodes(data.get("allowed_instruments"), "allowed_instruments", false)
                : DEFAULT_ALLOWED_INSTRUMENTS;
        Set<String> allowedStatuses = data.containsKey("allowed_statuses")
                ? configCodes(data.get("allowed_statuses"), "allowed_statuses", false)
                : DEFAULT_ALLOWED_STATUSES;
        Set<String> excludedStatuses = data.containsKey("excluded_statuses")
                ? configCodes(data.get("excluded_statuses"), "excluded_statuses", true)
                : DEFAULT_EXCLUDED_STATUSES;
        int maxDecimalPlaces = data.containsKey("max_decimal_places")
                ? configPositiveInt(data.get("max_decimal_places"), "max_decimal_places")
                : DEFAULT_MAX_DECIMAL_PLACES;

        return new ValidationConfig(
                dateFrom,
                dateTo,
                minNotional,
                maxNotional,
                maxAbsNetAmount,
                allowedCurrencies,
                allowedInstruments,
                allowedStatuses,
                excludedStatuses,
                tolerance,
                maxDecimalPlaces);
    }

    private static LocalDate configDate(Object raw, String key) {
        if (raw instanceof LocalDate date) {
            return date;
        }
        if (raw instanceof String s) {
            LocalDate parsed = Values.parseDate(s);
            if (parsed != null) {
                return parsed;
            }
        }
        throw new ConfigException(key + " must be an ISO date (YYYY-MM-DD), got "
                + Values.pyRepr(raw));
    }

    private static BigDecimal configDecimal(Object raw, String key) {
        if (raw instanceof Boolean) {
            throw new ConfigException(key + " must be a decimal string or number");
        }
        BigDecimal value;
        if (raw instanceof BigDecimal d) {
            value = d;
        } else if (raw instanceof Long || raw instanceof Integer || raw instanceof BigInteger) {
            value = new BigDecimal(raw.toString());
        } else if (raw instanceof Double d) {
            if (d.isNaN() || d.isInfinite()) {
                throw new ConfigException(key + " must be a finite decimal number");
            }
            value = BigDecimal.valueOf(d);
        } else if (raw instanceof String s) {
            String text = s.strip();
            if (text.matches("^[+-]?(?i:nan|snan|inf|infinity)$")) {
                throw new ConfigException(key + " must be a finite decimal number");
            }
            try {
                value = new BigDecimal(text);
            } catch (NumberFormatException ex) {
                throw new ConfigException(key + " must be a decimal number, got "
                        + Values.pyRepr(raw));
            }
        } else {
            throw new ConfigException(key + " must be a decimal string or number");
        }
        return value;
    }

    private static Set<String> configCodes(Object raw, String key, boolean allowEmpty) {
        if (!(raw instanceof List<?> list)) {
            throw new ConfigException(key + " must be a list of strings");
        }
        Set<String> items = new LinkedHashSet<>();
        for (Object item : list) {
            if (!(item instanceof String s) || s.strip().isEmpty()) {
                throw new ConfigException(key + " entries must be non-empty strings");
            }
            items.add(s.strip());
        }
        if (items.isEmpty() && !allowEmpty) {
            throw new ConfigException(key + " must not be empty");
        }
        return items;
    }

    private static int configPositiveInt(Object raw, String key) {
        if (raw instanceof Boolean || !(raw instanceof Long || raw instanceof Integer
                || raw instanceof BigInteger)) {
            throw new ConfigException(key + " must be a non-negative integer, got "
                    + Values.pyRepr(raw));
        }
        BigInteger value = new BigInteger(raw.toString());
        if (value.signum() < 0 || value.compareTo(BigInteger.valueOf(Integer.MAX_VALUE)) > 0) {
            throw new ConfigException(key + " must be a non-negative integer, got "
                    + Values.pyRepr(raw));
        }
        return value.intValueExact();
    }

    private static Set<String> unmodifiableSet(String... values) {
        Set<String> set = new LinkedHashSet<>(List.of(values));
        return Collections.unmodifiableSet(set);
    }

    @Override
    public boolean equals(Object other) {
        if (this == other) {
            return true;
        }
        if (!(other instanceof ValidationConfig that)) {
            return false;
        }
        return maxDecimalPlaces == that.maxDecimalPlaces
                && dateFrom.equals(that.dateFrom)
                && dateTo.equals(that.dateTo)
                && minNotional.compareTo(that.minNotional) == 0
                && maxNotional.compareTo(that.maxNotional) == 0
                && maxAbsNetAmount.compareTo(that.maxAbsNetAmount) == 0
                && allowedCurrencies.equals(that.allowedCurrencies)
                && allowedInstruments.equals(that.allowedInstruments)
                && allowedStatuses.equals(that.allowedStatuses)
                && excludedStatuses.equals(that.excludedStatuses)
                && reconciliationTolerance.compareTo(that.reconciliationTolerance) == 0;
    }

    @Override
    public int hashCode() {
        return Objects.hash(
                dateFrom,
                dateTo,
                minNotional.stripTrailingZeros(),
                maxNotional.stripTrailingZeros(),
                maxAbsNetAmount.stripTrailingZeros(),
                allowedCurrencies,
                allowedInstruments,
                allowedStatuses,
                excludedStatuses,
                reconciliationTolerance.stripTrailingZeros(),
                maxDecimalPlaces);
    }

    @Override
    public String toString() {
        return "ValidationConfig" + toDict();
    }
}
