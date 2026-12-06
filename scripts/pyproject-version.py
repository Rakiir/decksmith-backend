import sys
import re
from pathlib import Path

# Updates the project version number in pyproject.toml
path = Path("pyproject.toml")
version = sys.argv[1]

text = path.read_text()

# Update the project version
text = re.sub(
    r'(\[project\][\s\S]*?version\s*=\s*")[^"]+(")',
    rf"\g<1>{version}\g<2>",
    text,
    count=1
)

path.write_text(text)
