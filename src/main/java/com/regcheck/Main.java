package com.regcheck;

import com.regcheck.cli.Cli;

/** Executable entry point ({@code java -jar regcheck.jar ...}). */
public final class Main {

    private Main() {
    }

    public static void main(String[] args) {
        System.exit(Cli.main(args));
    }
}
