// ============================================================================
// LUKB Morgeninfo — Typst-Template Grundgerüst (Phase 2)
// Liest das importierte JSON-Dokument über `sys.inputs.at("morgeninfo_json")`.
// ============================================================================

#let payload = json(bytes(sys.inputs.at("morgeninfo_json")))
#let hl-terms = payload.at("highlight_terms", default: ())
#show: body => if hl-terms.len() > 0 { show regex("(?i)(" + hl-terms.join("|") + ")"): it => highlight(fill: rgb("#FDE047"), text(fill: rgb("#111827"), it)); body } else { body }
#let src = payload.source
#let companies = payload.part2_companies
#let macros = payload.part3_macro_news

#set page(paper: "a4", margin: (top: 2cm, bottom: 2cm, left: 1.5cm, right: 1.5cm))
#set text(font: ("Yoga Sans for LUKB Light", "Calibri", "Arial"), size: 9.5pt, lang: "de", region: "CH")

= LUKB Morgeninfo (#src.publication_date)

== Teil 2: Anlageinstrumente
#for c in companies [
  *#c.company_name* (#c.isin) — #c.rating | #c.price \
  *#c.headline* \
  #for p in c.paragraphs [
    #p \
  ]
  #v(0.5em)
]

#if macros.len() > 0 [
  == Teil 3: Fokus und Makro
  #for m in macros [
    *#m.headline* (#m.column) \
    #for p in m.paragraphs [
      #p \
    ]
    #v(0.5em)
  ]
]
