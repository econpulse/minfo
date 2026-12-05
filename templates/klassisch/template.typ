// ============================================================================
// LUKB Morgeninfo — Template "Klassisch" (Typst)
// Orientiert am klassischen LUKB-Morgeninfo-Layout (Teil 2 & Teil 3).
// ============================================================================

#let payload = json(bytes(sys.inputs.at("morgeninfo_json")))
#let hl-terms = payload.at("highlight_terms", default: ())
#show: body => if hl-terms.len() > 0 { show regex("(?i)(" + hl-terms.join("|") + ")"): it => highlight(fill: rgb("#FDE047"), text(fill: rgb("#111827"), it)); body } else { body }
#let src = payload.source
#let market-tables = payload.at("part1_market_tables", default: ())
#let companies = payload.part2_companies
#let macros = payload.part3_macro_news

// LUKB Farben (aus Referenz-PDF)
#let lukb-cyan = rgb("#4cb3df")
#let lukb-cyan-line = rgb("#99d4ed")
#let lukb-text = rgb("#1A2433")
#let lukb-black = rgb("#000000")

// Schriften gemäss LUKB Corporate Design (mit System-Fallbacks)
#let font-sans = ("Yoga Sans for LUKB", "Calibri", "Arial")
#let font-sans-bold = ("Yoga Sans for LUKB Bold", "Yoga Sans for LUKB", "Calibri", "Arial")
#let font-body = ("Yoga for LUKB Light", "Yoga Sans for LUKB Light", "Georgia", "Calibri", "Arial")

#let format-ch-date(iso) = {
  if iso == none or iso == "" { return "" }
  let parts = str(iso).split("-")
  if parts.len() == 3 {
    return parts.at(2) + "." + parts.at(1) + "." + parts.at(0)
  }
  return str(iso)
}

#let format-long-date(iso) = {
  if iso == none or iso == "" { return "" }
  let months = ("", "Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember")
  let parts = str(iso).split("-")
  if parts.len() == 3 {
    let m = int(parts.at(1))
    let d = parts.at(2)
    if m >= 1 and m <= 12 {
      return d + ". " + months.at(m) + " " + parts.at(0)
    }
  }
  return str(iso)
}

#let resolve-logo-path(p) = {
  if p == none or p == "" { return none }
  let s = str(p).trim()
  if s.starts-with("/") { s } else { "/assets/" + s }
}

#set document(
  title: "LUKB Morgeninfo (" + format-ch-date(src.publication_date) + ")",
  author: ("Luzerner Kantonalbank AG",),
)

#set page(
  paper: "a4",
  margin: (top: 30mm, bottom: 20mm, left: 13mm, right: 13mm),
  header-ascent: 10mm,
  header: align(left + top)[
    #v(6mm)
    #image("/LUKB-Logo.svg", width: 46mm)
  ],
  footer-descent: 6mm,
  footer: context {
    set text(font: font-sans, size: 7pt, fill: lukb-black)
    grid(
      columns: (1fr, auto, 18pt),
      align: (left, right, right),
      [Luzerner Kantonalbank AG],
      [#format-ch-date(src.publication_date)],
      [#counter(page).display("1/1", both: true)],
    )
  },
)

#set text(
  font: font-body,
  size: 9.5pt,
  fill: lukb-black,
  lang: "de",
  region: "CH",
)

#set par(
  justify: true,
  leading: 0.62em,
  spacing: 1.05em,
)

#let section-banner(subtitle) = {
  set par(justify: false, spacing: 0.35em)
  block(width: 100%, above: 0pt, below: 12pt)[
    #grid(
      columns: (1fr, auto),
      align: (left + bottom, right + bottom),
      [
        #text(font: font-sans, size: 20pt, weight: "regular", fill: lukb-black)[Morgeninfo] \
        #text(font: font-sans-bold, size: 20pt, weight: "bold", fill: lukb-black)[#subtitle]
      ],
      if src.publication_date != "" and src.at("sha256", default: "") != "composed" {
        text(font: font-sans, size: 9pt, fill: lukb-black)[#format-long-date(src.publication_date)]
      },
    )
    #v(4pt)
    #line(length: 100%, stroke: 0.5pt + lukb-black)
  ]
}

// ============================================================================
// Teil 1: Marktdaten-Tabellen (Seite 1, klassisches 2x2-Raster)
// ============================================================================
#if market-tables.len() > 0 [
  #section-banner("Aktuelle Marktdaten")

  #let render-classic-table(tbl) = {
    set par(justify: false)
    set text(font: font-sans, size: 7.8pt, fill: lukb-black)
    table(
      columns: (1fr, auto, auto, auto),
      stroke: none,
      inset: (x: 3pt, y: 2.8pt),
      align: (left, right, right, right),
      table.header(
        table.cell(colspan: 4, inset: (x: 0pt, bottom: 3pt))[
          #grid(
            columns: (1fr, auto, auto, auto),
            column-gutter: 6pt,
            align: (left + bottom, right + bottom, right + bottom, right + bottom),
            text(font: font-sans-bold, size: 9pt, weight: "bold", fill: lukb-black)[#tbl.title],
            text(size: 7pt, fill: lukb-black)[#tbl.value_label],
            text(size: 7pt, fill: lukb-black)[#tbl.change_1d_label],
            text(size: 7pt, fill: lukb-black)[#tbl.change_ytd_label],
          )
          #v(2pt)
          #line(length: 100%, stroke: 0.7pt + lukb-cyan)
        ],
      ),
      ..tbl.rows.map(r => (
        [#r.instrument],
        [#r.value],
        [#r.change_1d],
        [#r.change_ytd],
      )).flatten(),
    )
  }

  #grid(
    columns: (1fr, 1fr),
    column-gutter: 10mm,
    row-gutter: 8mm,
    ..market-tables.map(t => render-classic-table(t)),
  )

  #if companies.len() > 0 or macros.len() > 0 [
    #pagebreak(weak: true)
  ]
]

// ============================================================================
// Teil 2: Aktuelle News zu Anlageinstrumenten
// ============================================================================
#if companies.len() > 0 [
  #section-banner("Aktuelle News zu Anlageinstrumenten")

  #for (idx, comp) in companies.enumerate() [
    #let logo-path = resolve-logo-path(comp.at("logo_asset", default: none))
    #grid(
      columns: (42mm, 1fr),
      column-gutter: 5mm,
      align: (left + top, left + top),
      // Linke Info-Spalte (Anlagequalität, Instrument, Kurs, ISIN)
      block(breakable: false, width: 100%)[
        #set par(justify: false, leading: 0.45em, spacing: 0.5em)
        #if logo-path != none [
          #image(logo-path, width: 38mm, height: 18mm, fit: "contain")
          #v(4pt)
        ]
        #if comp.rating != "" [
          #text(font: font-sans-bold, size: 10pt, weight: "bold", fill: lukb-cyan)[
            LUKB Anlagequalität: \
            #comp.rating
          ]
          #v(6pt)
        ]
        #if comp.company_name != "" [
          #text(font: font-sans, size: 10pt, fill: lukb-black)[#comp.company_name]
          #v(4pt)
        ]
        #if comp.price != "" [
          #grid(
            columns: (auto, 1fr),
            align: (left, right),
            text(font: font-sans, size: 10pt)[Kurs],
            text(font: font-sans, size: 10pt)[#comp.price],
          )
          #v(-3pt)
          #line(length: 100%, stroke: 0.5pt + lukb-cyan-line)
          #v(3pt)
        ]
        #if comp.isin != "" [
          #grid(
            columns: (auto, 1fr),
            align: (left, right),
            text(font: font-sans, size: 10pt)[ISIN],
            text(font: font-sans, size: 10pt)[#comp.isin],
          )
          #v(-3pt)
          #line(length: 100%, stroke: 0.5pt + lukb-cyan-line)
        ]
        #let comp-pub = comp.at("publication_date", default: "")
        #if comp-pub != "" [
          #v(3pt)
          #grid(
            columns: (auto, 1fr),
            align: (left, right),
            text(font: font-sans, size: 9pt)[Datum],
            text(font: font-sans, size: 9pt)[#format-ch-date(comp-pub)],
          )
          #v(-3pt)
          #line(length: 100%, stroke: 0.5pt + lukb-cyan-line)
        ]
        #let chart-path = comp.at("chart_asset", default: none)
        #if chart-path != none and chart-path != "" [
          #v(8pt)
          #align(left)[#image(chart-path, width: 100%)]
        ]
      ],
      // Rechte Text-Spalte (Headline + Fliesstext)
      [
        #if comp.headline != "" [
          #block(below: 4pt, sticky: true)[
            #text(font: font-sans-bold, size: 10pt, weight: "bold", fill: lukb-black)[#comp.headline]
          ]
        ]
        #for p in comp.paragraphs [
          #p #parbreak()
        ]
      ],
    )
    #if idx < companies.len() - 1 [
      #v(18pt)
    ]
  ]
]

// ============================================================================
// Teil 3: Aktuelle Informationen zu Fokus und Makro
// ============================================================================
#if macros.len() > 0 [
  #if companies.len() > 0 [
    #pagebreak(weak: true)
  ]
  #section-banner("Aktuelle Informationen zu Fokus und Makro")

  #block(below: 8pt)[
    #text(font: font-sans, size: 8pt, fill: lukb-black)[#format-long-date(src.publication_date)]
  ]

  #let left-items = macros.filter(m => m.column == "left")
  #let right-items = macros.filter(m => m.column == "right")

  #let render-macro-column(items) = {
    for (idx, item) in items.enumerate() [
      #let item-pub = item.at("publication_date", default: "")
      #if item-pub != "" [
        #text(font: font-sans, size: 7.8pt, fill: lukb-cyan)[#format-ch-date(item-pub)] \
      ]
      #if item.headline != "" [
        #block(below: 4pt, sticky: true)[
          #text(font: font-sans-bold, size: 9.5pt, weight: "bold", fill: lukb-black)[#item.headline]
        ]
      ]
      #let body-paras = item.paragraphs.filter(p => not str(p).trim().starts-with("Fazit:"))
      #let fazit-paras = item.paragraphs.filter(p => str(p).trim().starts-with("Fazit:"))
      #let figs = item.at("figure_assets", default: ())
      #let caps = item.at("figure_captions", default: ())
      #for p in body-paras [
        #p #parbreak()
      ]
      #if figs.len() > 0 [
        #for (fidx, fig) in figs.enumerate() [
          #let fig-path = resolve-logo-path(fig)
          #if fig-path != none [
            #block(width: 100%, above: 4pt, below: 8pt, breakable: false)[
              #align(center)[#image(fig-path, width: 100%)]
              #if fidx < caps.len() and caps.at(fidx) != "" [
                #v(2pt)
                #align(center)[#text(font: font-sans, size: 7.5pt, fill: lukb-black)[#caps.at(fidx)]]
              ]
            ]
          ]
        ]
      ]
      #for p in fazit-paras [
        #p #parbreak()
      ]
      #if idx < items.len() - 1 [
        #v(14pt)
      ]
    ]
  }

  #grid(
    columns: (1fr, 1fr),
    column-gutter: 8mm,
    align: (left + top, left + top),
    render-macro-column(left-items),
    render-macro-column(right-items),
  )

  #v(1fr)
  #block(breakable: false, width: 100%, above: 12pt)[
    #set par(justify: false, leading: 0.45em, spacing: 0.4em)
    #text(font: font-sans, size: 8pt, fill: lukb-black)[
      Beratungscenter: Tel. +41 (0) 844 822 811, info\@lukb.ch, lukb.ch. Luzerner Kantonalbank AG, Pilatusstrasse 12, 6003 Luzern
    ]
    #v(2pt)
    #line(length: 100%, stroke: 0.5pt + lukb-black)
    #v(3pt)
    #text(font: font-sans, size: 6pt, fill: lukb-black)[
      Die in diesem Dokument verwendeten Informationen stammen aus Quellen, welche die Luzerner Kantonalbank AG als zuverlässig erachtet. Trotz sorgfältiger Bearbeitung übernimmt die LUKB keine Garantie für die Richtigkeit und Vollständigkeit dieser Veröffentlichung und der dargestellten Informationen. Die Publikation hat ausschliesslich informativen Charakter und ersetzt keinesfalls die persönliche Beratung durch unsere Kundenberater vor einem allfälligen Anlage- oder anderen Entscheid. Die Informationen können sich jederzeit und ohne vorherige Ankündigung ändern.
    ]
  ]
]
