# About this build

This documentation was built on **2026-12-18 16:36 UTC** from commit 03cd539 on branch main, for **notices 0.0.19** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 03cd5397bdc0d1a39a874f6e81b067007b95e052 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/thorwhalen/notices    |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | thorwhalen/notices                                                            |
| Run          | 50339534704                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 03cd5397bdc0d1a39a874f6e81b067007b95e052 (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.26  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                           |
|---------------|---------------------------|
| theme         | auto (Sphinx theme furo)  |
| accent        | #933239                   |
| api_generator | autosummary               |
| ignore        | tests/, scrap/, examples/ |
| agent_outputs | true                      |
| aggregates    | md                        |
| ai_artifacts  | true                      |

## Package on PyPI

Latest release: 0.0.19, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/thorwhalen/notices && cd notices
git checkout 03cd5397bdc0d1a39a874f6e81b067007b95e052
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
