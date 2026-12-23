# About this build

This documentation was built on **2026-12-23 11:24 UTC** from commit 881f4b9 on branch main, for **notices 0.0.22** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.22) is behind the latest release on PyPI (0.0.23): `pip install notices` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 881f4b9cab35895ca12ddc3dfc9cc4127fe1b734 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/thorwhalen/notices    |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | thorwhalen/notices                                                            |
| Run          | 51320024926                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 881f4b9cab35895ca12ddc3dfc9cc4127fe1b734 (in the history of the built commit) |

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

Latest release: 0.0.23, newer than the documented version (0.0.22).

## Reproduce

```bash
git clone https://github.com/thorwhalen/notices && cd notices
git checkout 881f4b9cab35895ca12ddc3dfc9cc4127fe1b734
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
