# notices.secrets

One way to name a secret in configuration: a reference, resolved on use.

A channel’s settings never hold a token or a topic directly unless the caller wrote it
there. They hold a reference that says where to find it:

- `env:NAME`: the environment variable `NAME`;
- `keychain:SERVICE` or `keychain:SERVICE/ACCOUNT`: the macOS login Keychain
  (`security find-generic-password -s SERVICE [-a ACCOUNT] -w`);
- `file:PATH`: the first line of a file (`~` expanded; an error names the path as
  written, never the expanded one);
- anything else: the literal value.

```pycon
>>> resolve("plain-value")
'plain-value'
>>> import os; os.environ["NOTICES_DOCTEST"] = "x1"; resolve("env:NOTICES_DOCTEST")
'x1'
```

### Module Attributes

| [`SUBPROCESS_TIMEOUT_S`](#notices.secrets.SUBPROCESS_TIMEOUT_S)   | Helper processes never hang their caller.   |
|-------------------------------------------------------------------------|---------------------------------------------|

### Functions

| [`resolve`](#notices.secrets.resolve)(ref, \*[, required, what])   | The value a reference names; raise [`MissingSecret`](#notices.secrets.MissingSecret) if required and absent.   |
|---------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------|

### Exceptions

| [`MissingSecret`](#notices.secrets.MissingSecret)   | A secret reference that resolved to nothing; the message says where it looked.   |
|------------------------------------------------------------------|----------------------------------------------------------------------------------|

### *exception* notices.secrets.MissingSecret

Bases: [`LookupError`](https://docs.python.org/3/builtins/exceptions.html#LookupError)

A secret reference that resolved to nothing; the message says where it looked.

### notices.secrets.SUBPROCESS_TIMEOUT_S *= 15*

Helper processes never hang their caller.

### notices.secrets.resolve(ref, `*`, required=True, what='secret')

The value a reference names; raise [`MissingSecret`](#notices.secrets.MissingSecret) if required and absent.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)
