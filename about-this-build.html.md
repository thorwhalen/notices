# About this build

This documentation was built on **2026-12-14 19:03 UTC** from commit f6afe31 on branch main, for **notices 0.0.18** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | f6afe31d0c9661f4028231aa341c3c7f38084a20 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/thorwhalen/notices    |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | thorwhalen/notices                                                            |
| Run          | 49367403676                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | f6afe31d0c9661f4028231aa341c3c7f38084a20 (in the history of the built commit) |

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

Latest release: 0.0.18, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/thorwhalen/notices && cd notices
git checkout f6afe31d0c9661f4028231aa341c3c7f38084a20
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
