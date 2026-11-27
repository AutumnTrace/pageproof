# pageproof

Checks an exported PDF for section headings that end up on a different page
from the first line of their section.

Work in progress: the checker and its HTML report work; packaging comes next.

```
uv sync
uv run pageproof check examples/resume-broken-a4.pdf --rules examples/rules.yml
uv run pytest
```
