# About this build

This documentation was built on **2026-12-18 16:50 UTC** from commit c327953 on branch main, for **notices 0.0.21** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.21) is ahead of the latest release on PyPI (0.0.20): these docs describe unreleased code.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | c3279539a549737d870d73022e70fda6ea1212a5 |
| Branch              | main                                     |
| Tags at this commit | 0.0.21                                   |
| Working tree        | clean                                    |
| Remote              | https://github.com/thorwhalen/notices    |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | thorwhalen/notices                                                            |
| Run          | 50342046442                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 50fab30817dafef4cc51681d09236b2f268dbbf2 (in the history of the built commit) |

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

Latest release: 0.0.20, older than the documented version (0.0.21).

## Reproduce

```bash
git clone https://github.com/thorwhalen/notices && cd notices
git checkout c3279539a549737d870d73022e70fda6ea1212a5
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
