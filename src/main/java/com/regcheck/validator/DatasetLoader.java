package com.regcheck.validator;

import com.regcheck.json.Json;
import com.regcheck.json.JsonParseException;
import com.regcheck.model.DatasetMeta;
import com.regcheck.model.InputException;
import com.regcheck.model.LoadedDataset;
import com.regcheck.util.PosixPath;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Dataset loading: CSV or JSON in, fingerprint and shape metadata out.
 *
 * <p>CSV: first row is the header, subsequent rows are records.
 * JSON: an array of objects; object keys form the column set.
 *
 * <p>{@code row} numbers used in findings are 1-based record numbers within the dataset
 * (CSV: first data row after the header is row 1).
 */
public final class DatasetLoader {

    private DatasetLoader() {
    }

    public static LoadedDataset loadDataset(String pathText, String dataset) {
        Path filePath = Path.of(pathText);
        if (!Files.isRegularFile(filePath)) {
            throw new InputException(dataset + " dataset not found: " + PosixPath.of(filePath));
        }

        String suffix = suffixOf(filePath);
        byte[] raw;
        try {
            raw = Files.readAllBytes(filePath);
        } catch (IOException ex) {
            throw new InputException("cannot read " + dataset + " dataset " + PosixPath.of(filePath)
                    + ": " + ex.getMessage(), ex);
        }
        String text = decodeUtf8Sig(raw, dataset + " dataset is not valid UTF-8: "
                + PosixPath.of(filePath));

        String fmt;
        List<String> columns;
        List<Map<String, Object>> rows;

        if (".csv".equals(suffix)) {
            fmt = "csv";
            CsvReader.CsvData data = CsvReader.read(text);
            if (data == null) {
                throw new InputException(dataset + " dataset has no header row: "
                        + PosixPath.of(filePath));
            }
            columns = data.columns();
            rows = data.rows();
        } else if (".json".equals(suffix)) {
            fmt = "json";
            Object payload;
            try {
                payload = Json.parse(text);
            } catch (JsonParseException ex) {
                throw new InputException(dataset + " dataset is not valid JSON: " + ex.getMessage());
            }
            if (!(payload instanceof List<?> items)) {
                throw new InputException(dataset
                        + " dataset JSON must be an array of objects: " + PosixPath.of(filePath));
            }
            List<String> cols = new ArrayList<>();
            Set<String> seen = new LinkedHashSet<>();
            List<Map<String, Object>> jsonRows = new ArrayList<>();
            for (Object item : items) {
                if (!(item instanceof Map<?, ?> itemMap)) {
                    throw new InputException(dataset
                            + " dataset JSON array must contain only objects: "
                            + PosixPath.of(filePath));
                }
                Map<String, Object> row = new LinkedHashMap<>();
                for (Map.Entry<?, ?> entry : itemMap.entrySet()) {
                    String key = String.valueOf(entry.getKey());
                    if (seen.add(key)) {
                        cols.add(key);
                    }
                    row.put(key, entry.getValue());
                }
                jsonRows.add(row);
            }
            columns = cols;
            rows = jsonRows;
        } else {
            throw new InputException("unsupported format for " + dataset + " dataset: '" + suffix
                    + "' (expected .csv or .json): " + PosixPath.of(filePath));
        }

        DatasetMeta meta = new DatasetMeta(
                dataset,
                PosixPath.of(filePath),
                fmt,
                sha256Hex(raw),
                raw.length,
                rows.size(),
                List.copyOf(columns));
        return new LoadedDataset(meta, List.copyOf(columns), rows);
    }

    private static String suffixOf(Path path) {
        Path fileName = path.getFileName();
        if (fileName == null) {
            return "";
        }
        String name = fileName.toString();
        int idx = name.lastIndexOf('.');
        if (idx <= 0 || idx == name.length() - 1) {
            return "";
        }
        return name.substring(idx).toLowerCase();
    }

    public static String decodeUtf8Sig(byte[] raw, String errorMessage) {
        try {
            String text = StandardCharsets.UTF_8.newDecoder()
                    .onMalformedInput(CodingErrorAction.REPORT)
                    .onUnmappableCharacter(CodingErrorAction.REPORT)
                    .decode(ByteBuffer.wrap(raw))
                    .toString();
            if (text.startsWith("\uFEFF")) {
                text = text.substring(1);
            }
            return text;
        } catch (CharacterCodingException ex) {
            throw new InputException(errorMessage, ex);
        }
    }

    static String sha256Hex(byte[] raw) {
        MessageDigest digest = newSha256();
        return toHex(digest.digest(raw));
    }

    static MessageDigest newSha256() {
        try {
            return MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException ex) {
            throw new IllegalStateException("SHA-256 is not available", ex);
        }
    }

    public static String toHex(byte[] bytes) {
        StringBuilder sb = new StringBuilder(bytes.length * 2);
        for (byte b : bytes) {
            int value = b & 0xff;
            if (value < 0x10) {
                sb.append('0');
            }
            sb.append(Integer.toHexString(value));
        }
        return sb.toString();
    }
}
