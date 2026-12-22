---
type: regex
pattern: '^(?![\s\S]*\ntask (\S+) status=(?!dropped )\S+ [^\n]*(?=\n)(?![\s\S]*\norder spec/invoice-tools:[^\n]* \1[ \n]))(?![\s\S]*\nneeds (\S+) (\S+)(?=\n)(?![\s\S]*\norder spec/invoice-tools:[^\n]* \3 (?:[^\n]* )?\2[ \n]))(?=[\s\S]*\norder spec/invoice-tools: (?:task/put-an-invoices-menu-in-the-top-bar task/export-invoices-as-csv-from-the-invoices-menu|task/export-invoices-as-csv-from-the-invoices-menu task/put-an-invoices-menu-in-the-top-bar) (?:\S+ )+task/print-an-invoice-from-the-invoices-menu[ \n])'
target:
  source: file
  path: lore-plugin/records-left.txt
---
