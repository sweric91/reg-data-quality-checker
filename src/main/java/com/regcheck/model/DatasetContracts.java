package com.regcheck.model;

import java.util.List;

/** Column contracts for the two regulatory reporting datasets. */
public final class DatasetContracts {

    public static final List<String> TRADE_REQUIRED_COLUMNS = List.of(
            "trade_id",
            "trade_date",
            "portfolio",
            "instrument_type",
            "currency",
            "notional_amount",
            "net_amount",
            "counterparty_id",
            "status");

    public static final List<String> SUMMARY_REQUIRED_COLUMNS = List.of(
            "portfolio",
            "currency",
            "trade_count",
            "total_notional",
            "total_net_amount");

    private DatasetContracts() {
    }
}
