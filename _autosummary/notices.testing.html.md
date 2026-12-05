# notices.testing

What a channel plugin must pass, and the fakes to test with, shipped with the core.

A plugin’s test module subclasses [`ChannelContract`](#notices.testing.ChannelContract) and says how to build the
channel with its transport faked:

```default
from notices.testing import ChannelContract, FakeHttp

class TestNtfy(ChannelContract):
    def make_channel(self):
        self.http = FakeHttp()
        return NtfyChannel("t", topic="test-topic", opener=self.http)
```

pytest then runs every `test_*` method of the contract against it, plus the plugin’s own
tests. The contract checks the promises the facade relies on: declared capabilities are in
the vocabulary, `send` returns a receipt for the right notice with a handle, the optional
operations exist exactly when declared, dropped actions are noted rather than silent, and
`check` never raises. [`no_network()`](#notices.testing.no_network) makes any real socket connection an error, so a
test that forgot to fake its transport fails instead of notifying someone.

### Functions

| `fake_links`(notice_id, kind[, value])                        |                                                                                       |
|---------------------------------------------------------------|---------------------------------------------------------------------------------------|
| [`no_network`](#notices.testing.no_network)() | Within this block, a non-loopback connection or any subprocess raises `RuntimeError`. |
| `sample_notice`(\*\*overrides)                                |                                                                                       |

### Classes

| [`ChannelContract`](#notices.testing.ChannelContract)()     | Mixin of tests every channel must pass.                                                                                                                         |
|------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`FakeHttp`](#notices.testing.FakeHttp)([responses]) | An `opener` for [`notices.channels.base.http()`](notices.channels.base.html.md#notices.channels.base.http) that records requests.                 |
| [`FakeRun`](#notices.testing.FakeRun)([outputs])    | A stand-in for [`notices.channels.base.run()`](notices.channels.base.html.md#notices.channels.base.run): records commands, returns canned output. |

### *class* notices.testing.ChannelContract

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Mixin of tests every channel must pass. Subclass it as `Test<Plugin>`.

### *class* notices.testing.FakeHttp(responses=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

An `opener` for [`notices.channels.base.http()`](notices.channels.base.html.md#notices.channels.base.http) that records requests.

`responses` is a list of `(status, body)` returned in order (the last one repeats);
`body` may be bytes, str or any JSON-able value.

### *class* notices.testing.FakeRun(outputs=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A stand-in for [`notices.channels.base.run()`](notices.channels.base.html.md#notices.channels.base.run): records commands, returns canned output.

### notices.testing.no_network()

Within this block, a non-loopback connection or any subprocess raises `RuntimeError`.

So a plugin test that forgot to fake its transport (`opener=`) or its helper command
(`run=`) fails instead of pushing to a phone or creating a real reminder.
