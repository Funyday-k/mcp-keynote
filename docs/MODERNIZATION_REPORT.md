# How background editing works

1. Read-only Apple Events identify the saved document and detect unsaved edits. The server reads inactive slides from the archive to avoid navigation.
2. The editor parses IWA records, updates local styles or equation resources and validates a staged archive. EquationKit renders formula previews locally.
3. The macOS helper checks file digests under `NSFileCoordinator` write access. Ordinary write coordination lets Keynote reload the file. The replacement option closed the document in testing.
4. The server rereads the saved data and checks document identity. A warning after commit requires inspection before any retry.

Legacy AppleScript commands remain available outside background mode. See [capabilities](CAPABILITY_MATRIX.md) and [verification](FIDELITY_REPORT.md).

Archive references include [TSWPArchives](https://github.com/obriensp/iWorkFileFormat/blob/master/iWorkFileInspector/iWorkFileInspector/Messages/Proto/TSWPArchives.proto) and [TSDArchives](https://github.com/obriensp/iWorkFileFormat/blob/master/iWorkFileInspector/iWorkFileInspector/Messages/Proto/TSDArchives.proto).
