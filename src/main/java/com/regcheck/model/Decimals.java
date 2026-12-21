package com.regcheck.model;

import java.math.BigDecimal;
import java.math.MathContext;
import java.math.RoundingMode;

/**
 * Exact-decimal policy for regcheck.
 *
 * <p>All monetary values ({@code notional_amount}, {@code net_amount},
 * {@code total_notional}, {@code total_net_amount}), thresholds and
 * reconciliation sums are represented as {@link BigDecimal}; binary floating
 * point is never used for monetary arithmetic.
 *
 * <ul>
 *   <li><b>Parsing.</b> CSV/JSON text is parsed directly with {@link BigDecimal}
 *       (the JSON reader keeps number literals as {@code BigDecimal}), so the
 *       decimal value in the file is reproduced exactly.</li>
 *   <li><b>Arithmetic context.</b> Every validation/reconciliation run uses
 *       {@link #CONTEXT} ({@code prec=50}, {@code ROUND_HALF_UP}) for arithmetic
 *       operations. That precision is orders of magnitude larger than the
 *       2-decimal scale of the input contracts, so additions of realistic
 *       notional amounts are exact and no intermediate rounding can leak into
 *       a tie-out.</li>
 *   <li><b>No rounding during checks.</b> Validation compares exact decimals
 *       ({@code <}, {@code >}, {@code abs(a - b) > tolerance}); nothing is
 *       quantized or rounded before comparison.</li>
 *   <li><b>Output.</b> Decimal values are serialized as plain base-10 strings
 *       ({@link BigDecimal#toPlainString()}), never scientific notation, so
 *       reports remain byte-for-byte reproducible.</li>
 * </ul>
 */
public final class Decimals {

    /** Working precision for exact-decimal arithmetic. */
    public static final int PRECISION = 50;

    /** Rounding mode used for any explicit quantization. */
    public static final RoundingMode ROUNDING = RoundingMode.HALF_UP;

    /** Shared working context: 50 significant digits, HALF_UP. */
    public static final MathContext CONTEXT = new MathContext(PRECISION, ROUNDING);

    /** Constant {@code 0} used as the seed of reconciliation sums. */
    public static final BigDecimal ZERO = new BigDecimal("0");

    private Decimals() {
    }

    /** Context-bound addition ({@code prec=50}, HALF_UP). */
    public static BigDecimal add(BigDecimal left, BigDecimal right) {
        return left.add(right, CONTEXT);
    }

    /** Context-bound subtraction ({@code prec=50}, HALF_UP). */
    public static BigDecimal subtract(BigDecimal left, BigDecimal right) {
        return left.subtract(right, CONTEXT);
    }

    /** Context-bound multiplication ({@code prec=50}, HALF_UP). */
    public static BigDecimal multiply(BigDecimal left, BigDecimal right) {
        return left.multiply(right, CONTEXT);
    }

    /** Absolute value (scale preserved). */
    public static BigDecimal abs(BigDecimal value) {
        return value.abs();
    }

    /**
     * Explicitly round {@code value} to {@code places} decimal places (HALF_UP).
     *
     * <p>Validation and reconciliation never round; this helper exists for callers
     * that need a defined, documented rounding step (for example to print a derived
     * figure) and keeps the rounding mode in one place.
     */
    public static BigDecimal quantizeDecimal(BigDecimal value, int places) {
        if (places < 0) {
            throw new IllegalArgumentException("places must not be negative");
        }
        return value.setScale(places, ROUNDING);
    }

    /** Plain decimal string (never scientific notation). */
    public static String decStr(BigDecimal value) {
        return value.toPlainString();
    }

    /**
     * Number of decimal places carried by the value (digits after the decimal point;
     * zero for integral values, including exponent-form literals such as {@code 1E+3}).
     */
    public static int decimalPlaces(BigDecimal value) {
        int scale = value.scale();
        return Math.max(scale, 0);
    }
}
