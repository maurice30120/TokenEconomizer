# Vibe 3.2.0 hook captures

These payloads were recorded from the stdin of each native hook in a real `vibe -p` run of the
built package. The harness used an isolated home and a scripted OpenAI-compatible provider on
loopback; its model requested `file_system.bash` to run `printf vibe-ok`. The hook launcher was
wrapped only to record stdin before forwarding it unchanged to the original launcher.

The repository and transcript paths, session ID and turn ID were replaced consistently with
placeholders. All other fields, including the tool output and timing, are as captured. Replay tests
replace the two paths with temporary paths and invoke the production dispatcher; Vibe is not
required for those tests.
