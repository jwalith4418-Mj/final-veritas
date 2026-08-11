"""Enterprise integration. ARCHITECTURE §21.

The strategy in one line: integrate with the *standards the incumbents were
compelled to support*, not with the incumbents.
  - SARIF  -> GitHub / GitLab / Azure DevOps / every major IDE
  - ReqIF  -> DOORS, Polarion, Codebeamer, Jama, Cameo, Dassault
  - CSV/XLSX -> the spreadsheet that actually holds the mass budget
"""
from . import ci, reqif, sarif, tabular
__all__ = ["ci", "reqif", "sarif", "tabular"]
