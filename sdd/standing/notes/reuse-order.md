---
id: reuse-order
section: "Reuse first — check these before writing new code"
source: "human"
applies_to: []
rule: "Check repository helpers, the standard library and declared dependencies before adding a package."
---
Then the repository's own helpers, the standard library and any other declared dependency. A new
package is added only when none of these covers the need and the code it replaces is substantial.
