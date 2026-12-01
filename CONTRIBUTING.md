# Contributing

Open an issue before a change that alters the case format, a verdict or a command.

Before sending a change, run from the checkout:

```sh
python -m pip install ".[mcp,test]"
python -B -m unittest discover -s tests
python -B spec/examples/test_rules.py
python -B recorder-v0.1/run.py
```

The last command needs Node.js 22.18 or later. A change to a deciding path comes with a test that fails without it.
