// ============================================================================
// LUKB Morgeninfo — Template "Editorial Tufte" (Margin-Notes-Stil, Typst)
// Inspiriert von Edward Tufte & Article-Editor (`investment_tufte`):
//   - Linke Marginalspalte (48mm) für Logos, ISIN, Kurs & Rating-Akzent
//   - Breite Lesespalte (1fr) mit ruhiger Typografie & goldenen/cyan Fazit-Linien
// ============================================================================

#let payload = json(bytes(sys.inputs.at("morgeninfo_json")))
#let hl-terms = payload.at("highlight_terms", default: ())
#show: body => if hl-terms.len() > 0 { show regex("(?i)(" + hl-terms.join("|") + ")"): it => highlight(fill: rgb("#FDE047"), text(fill: rgb("#111827"), it)); body } else { body }
#let src = payload.source
#let market-tables = payload.at("part1_market_tables", default: ())
#let companies = payload.part2_companies
#let macros = payload.part3_macro_news

#let lukb-navy = rgb("#002855")
#let lukb-blue = rgb("#005A9C")
#let lukb-blue-50 = rgb("#E4F4FE")
#let lukb-cyan = rgb("#009FE3")
#let lukb-gold = rgb("#C59B27")
#let lukb-gold-bg = rgb("#FEF9EC")
#let lukb-text = rgb("#1A2433")
#let lukb-muted = rgb("#5A687C")
#let lukb-surface = rgb("#F4F7FA")
#let lukb-border = rgb("#D6DEE8")

#let font-body = ("Yoga Sans for LUKB Light", "Yoga Sans for LUKB", "Calibri Light", "Calibri", "Arial")
#let font-heading = ("Yoga Sans for LUKB Medium", "Yoga Sans for LUKB Bold", "Yoga Sans for LUKB", "Calibri", "Arial")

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
    let d = int(parts.at(2))
    if m >= 1 and m <= 12 {
      return str(d) + ". " + months.at(m) + " " + parts.at(0)
    }
  }
  return str(iso)
}

#let resolve-logo-path(p) = {
  if p == none or p == "" { return none }
  let s = str(p).trim()
  if s.starts-with("/") { s } else { "/assets/" + s }
}

#let render-editorial-paragraph(p, accent: lukb-cyan) = {
  let trimmed = str(p).trim()
  if trimmed.starts-with("Fazit:") {
    let rest = trimmed.slice(6).trim()
    block(
      width: 100%,
      stroke: (left: 2pt + accent),
      inset: (left: 10pt, top: 2pt, bottom: 2pt),
      above: 14pt,
      below: 14pt,
    )[
      #text(font: font-heading, weight: "bold", fill: lukb-navy, size: 9.5pt)[Fazit — ]
      #text(font: font-body, fill: lukb-text, size: 9.5pt)[#rest]
    ]
  } else {
    [#trimmed #parbreak()]
  }
}

#set document(
  title: "LUKB Morgeninfo (Editorial) — " + format-long-date(src.publication_date),
  author: ("LUKB Investment Office",),
)

#set page(
  paper: "a4",
  margin: (top: 22mm, bottom: 18mm, left: 15mm, right: 15mm),
  header-ascent: 7mm,
  header: context {
    if counter(page).get().first() > 1 [
      #set text(font: font-body, size: 7.8pt, fill: lukb-muted)
      #grid(
        columns: (auto, 1fr),
        align: (left + horizon, right + horizon),
        image("/LUKB-Logo.svg", width: 26mm),
        [Morgeninfo · Editorial · #format-long-date(src.publication_date)],
      )
      #v(3pt)
      #line(length: 100%, stroke: 0.4pt + lukb-border)
    ]
  },
  footer-descent: 6mm,
  footer: context {
    set text(font: font-body, size: 7.5pt, fill: lukb-muted)
    line(length: 100%, stroke: 0.4pt + lukb-border)
    v(4pt)
    grid(
      columns: (1fr, auto),
      align: (left, right),
      [Luzerner Kantonalbank AG · Investment Office · #format-ch-date(src.publication_date)],
      [Seite #counter(page).display("1 von 1", both: true)],
    )
  },
)

#set text(
  font: font-body,
  size: 9.5pt,
  fill: lukb-text,
  lang: "de",
  region: "CH",
  hyphenate: true,
)

#set par(
  justify: true,
  leading: 0.7em,
  spacing: 0.9em,
)

// Minimalistischer Editorial-Kopf (Seite 1)
#block(width: 100%, below: 18pt)[
  #set par(justify: false)
  #grid(
    columns: (auto, 1fr),
    align: (left + horizon, right + horizon),
    image("/LUKB-Logo.svg", width: 38mm),
    text(font: font-heading, size: 8pt, fill: lukb-gold, weight: "bold")[
      FINANZANALYSE · #upper(format-long-date(src.publication_date))
    ],
  )
  #v(10pt)
  #line(length: 100%, stroke: 1.5pt + lukb-navy)
  #v(8pt)
  #text(font: font-heading, size: 20pt, weight: "bold", fill: lukb-navy)[
    Morgeninfo
  ] \
  #text(font: font-body, size: 11.5pt, fill: lukb-muted)[
    Aktuelle Informationen zu Anlageinstrumenten, Fokus & Makro
  ]
  #v(8pt)
  #line(length: 100%, stroke: 0.5pt + lukb-border)
]

// ============================================================================
// Teil 1: Marktdaten im Tufte-Margin-Stil (kombiniert mit Teil 2 auf Seite 1)
// ============================================================================
#if market-tables.len() > 0 [
  #let delta-color(s) = {
    let t = str(s).trim()
    if t.starts-with("-") and not t.starts-with("-0.0") { rgb("#B91C1C") }
    else if t.ends-with("%") and not t.starts-with("0.0") and not t.starts-with("-0.0") { rgb("#15803D") }
    else { lukb-text }
  }

  #let render-tufte-table(tbl) = {
    set par(justify: false)
    set text(font: font-body, size: 7.2pt, fill: lukb-text)
    table(
      columns: (1fr, auto, auto, auto),
      stroke: (x, y) => if y == 0 { (top: 0.9pt + lukb-navy, bottom: 0.5pt + lukb-border) } else { (bottom: 0.25pt + lukb-border) },
      inset: (x: 2.5pt, y: 2pt),
      align: (left, right, right, right),
      table.header(
        text(font: font-heading, size: 7.8pt, weight: "bold", fill: lukb-navy)[#tbl.title],
        text(size: 6.5pt, fill: lukb-muted)[#tbl.value_label],
        text(size: 6.5pt, fill: lukb-muted)[#tbl.change_1d_label],
        text(size: 6.5pt, fill: lukb-muted)[#tbl.change_ytd_label],
      ),
      ..tbl.rows.map(r => (
        [#r.instrument],
        [#r.value],
        text(fill: delta-color(r.change_1d))[#r.change_1d],
        text(fill: delta-color(r.change_ytd))[#r.change_ytd],
      )).flatten(),
    )
  }

  #grid(
    columns: (46mm, 1fr),
    column-gutter: 8mm,
    align: (left + top, left + top),
    [
      #text(font: font-heading, size: 8.5pt, weight: "bold", fill: lukb-muted)[
        TEIL 1 · MARKTÜBERBLICK
      ] \
      #v(3pt)
      #text(font: font-body, size: 7.8pt, fill: lukb-muted)[
        Aktuelle Schlusskurse & Indikationen vom #format-ch-date(src.publication_date)
      ]
    ],
    grid(
      columns: (1fr, 1fr),
      column-gutter: 8pt,
      row-gutter: 8pt,
      ..market-tables.map(t => render-tufte-table(t)),
    ),
  )
  #v(14pt)
  #line(length: 100%, stroke: 0.4pt + lukb-border)
  #v(12pt)
]

// ============================================================================
// Teil 2: Anlageinstrumente im Tufte-Margin-Layout
// ============================================================================
#if companies.len() > 0 [
  #grid(
    columns: (46mm, 1fr),
    column-gutter: 8mm,
    [
      #text(font: font-heading, size: 8.5pt, weight: "bold", fill: lukb-muted)[
        TEIL 2 · #companies.len() INSTRUMENTE
      ]
    ],
    [
      #text(font: font-heading, size: 12pt, weight: "bold", fill: lukb-navy)[
        Anlageinstrumente
      ]
      #v(2pt)
      #line(length: 30mm, stroke: 1.8pt + lukb-cyan)
    ],
  )
  #v(12pt)

  #for (idx, comp) in companies.enumerate() [
    #let r-low = lower(str(comp.rating).trim())
    #let is-fav = r-low == "favorisiert"
    #let is-gut = r-low == "gut"
    #let is-bad = r-low == "mangelhaft"
    #let accent = if is-fav { rgb("#15803D") } else if is-gut { rgb("#D97706") } else if is-bad { rgb("#DC2626") } else { lukb-cyan }
    #let badge-bg = if is-fav { rgb("#ECFDF5") } else if is-gut { rgb("#FEF3C7") } else if is-bad { rgb("#FEF2F2") } else { lukb-blue-50 }
    #let badge-fg = if is-fav { rgb("#166534") } else if is-gut { rgb("#92400E") } else if is-bad { rgb("#991B1B") } else { lukb-navy }
    #let logo-path = resolve-logo-path(comp.at("logo_asset", default: none))

    #grid(
      columns: (46mm, 1fr),
      column-gutter: 8mm,
      align: (left + top, left + top),
      // Linke Marginalspalte
      block(
        width: 100%,
        breakable: false,
        inset: (top: 2pt, right: 6pt),
        stroke: (top: 1.5pt + accent),
      )[
        #set par(justify: false, leading: 0.45em, spacing: 0.4em)
        #v(6pt)
        #if logo-path != none [
          #image(logo-path, width: 34mm, height: 12mm, fit: "contain")
          #v(5pt)
        ]
        #text(font: font-heading, size: 10.5pt, weight: "bold", fill: lukb-navy)[
          #comp.company_name
        ]
        #if comp.rating != "" [
          #v(4pt)
          #box(
            fill: badge-bg,
            stroke: 0.5pt + accent,
            radius: 999pt,
            inset: (x: 7pt, y: 2.5pt),
          )[
            #text(font: font-heading, size: 7.5pt, weight: "bold", fill: badge-fg)[
              #comp.rating
            ]
          ]
        ]
        #let comp-pub = comp.at("publication_date", default: "")
        #if comp.price != "" or comp.isin != "" or comp-pub != "" [
          #v(6pt)
          #text(font: font-body, size: 8pt, fill: lukb-muted)[
            #if comp.price != "" [Kurs: #text(fill: lukb-text)[#comp.price] \ ]
            #if comp.isin != "" [ISIN: #comp.isin \ ]
            #if comp-pub != "" [Datum: #text(fill: lukb-text)[#format-ch-date(comp-pub)]]
          ]
        ]
        #let chart-path = comp.at("chart_asset", default: none)
        #if chart-path != none and chart-path != "" [
          #v(8pt)
          #box(
            width: 100%,
            fill: white,
            stroke: 0.4pt + lukb-border,
            radius: 3pt,
            inset: (x: 4pt, y: 4pt),
          )[
            #align(left)[#image(chart-path, width: 100%)]
          ]
        ]
      ],
      // Rechte Lesespalte
      [
        #if comp.headline != "" [
          #block(below: 6pt, sticky: true)[
            #set par(justify: false)
            #text(font: font-heading, size: 11.5pt, weight: "bold", fill: lukb-blue)[
              #comp.headline
            ]
          ]
        ]
        #for p in comp.paragraphs [
          #render-editorial-paragraph(p, accent: accent)
        ]
      ],
    )

    #if idx < companies.len() - 1 [
      #v(14pt)
      #line(length: 100%, stroke: 0.35pt + lukb-border)
      #v(14pt)
    ]
  ]
]

// ============================================================================
// Teil 3: Fokus & Makro im Tufte-Margin-Layout
// ============================================================================
#if macros.len() > 0 [
  #if companies.len() > 0 [
    #pagebreak(weak: true)
  ]

  #grid(
    columns: (46mm, 1fr),
    column-gutter: 8mm,
    [
      #text(font: font-heading, size: 8.5pt, weight: "bold", fill: lukb-muted)[
        TEIL 3 · KONJUNKTUR & POLITIK
      ]
    ],
    [
      #text(font: font-heading, size: 12pt, weight: "bold", fill: lukb-navy)[
        Fokus & Makro
      ]
      #v(2pt)
      #line(length: 30mm, stroke: 1.8pt + lukb-gold)
    ],
  )
  #v(12pt)

  #for (idx, item) in macros.enumerate() [
    #grid(
      columns: (46mm, 1fr),
      column-gutter: 8mm,
      align: (left + top, left + top),
      block(
        width: 100%,
        breakable: false,
        inset: (top: 2pt, right: 6pt),
        stroke: (top: 1.5pt + lukb-gold),
      )[
        #v(6pt)
        #text(font: font-heading, size: 8.5pt, weight: "bold", fill: lukb-navy)[
          Makro-Kommentar
        ] \
        #let item-pub = item.at("publication_date", default: "")
        #text(font: font-body, size: 8pt, fill: lukb-muted)[
          #format-long-date(if item-pub != "" { item-pub } else { src.publication_date })
        ]
      ],
      [
        #if item.headline != "" [
          #block(below: 6pt, sticky: true)[
            #set par(justify: false)
            #text(font: font-heading, size: 11.5pt, weight: "bold", fill: lukb-blue)[
              #item.headline
            ]
          ]
        ]
        #let body-paras = item.paragraphs.filter(p => not str(p).trim().starts-with("Fazit:"))
        #let fazit-paras = item.paragraphs.filter(p => str(p).trim().starts-with("Fazit:"))
        #let figs = item.at("figure_assets", default: ())
        #let caps = item.at("figure_captions", default: ())
        #for p in body-paras [
          #render-editorial-paragraph(p, accent: lukb-gold)
        ]
        #if figs.len() > 0 [
          #for (fidx, fig) in figs.enumerate() [
            #let fig-path = resolve-logo-path(fig)
            #if fig-path != none [
              #block(
                width: 100%,
                fill: white,
                stroke: 0.4pt + lukb-border,
                radius: 3pt,
                inset: 6pt,
                above: 6pt,
                below: 10pt,
                breakable: false,
              )[
                #align(center)[#image(fig-path, width: 100%)]
                #if fidx < caps.len() and caps.at(fidx) != "" [
                  #v(3pt)
                  #align(center)[#text(font: font-body, size: 7.5pt, fill: lukb-muted)[#caps.at(fidx)]]
                ]
              ]
            ]
          ]
        ]
        #for p in fazit-paras [
          #render-editorial-paragraph(p, accent: lukb-gold)
        ]
      ],
    )
    #if idx < macros.len() - 1 [
      #v(14pt)
      #line(length: 100%, stroke: 0.35pt + lukb-border)
      #v(14pt)
    ]
  ]

  #v(1fr)
  #block(
    width: 100%,
    fill: lukb-surface,
    stroke: 0.4pt + lukb-border,
    radius: 4pt,
    inset: 9pt,
    breakable: false,
    above: 14pt,
  )[
    #set par(justify: false, leading: 0.45em, spacing: 0.4em)
    #text(font: font-heading, size: 7.5pt, weight: "bold", fill: lukb-navy)[
      Beratungscenter: Tel. +41 (0) 844 822 811 · info\@lukb.ch · lukb.ch · Luzerner Kantonalbank AG, Pilatusstrasse 12, 6003 Luzern
    ] \
    #text(font: font-body, size: 6pt, fill: lukb-muted)[
      Die in diesem Dokument verwendeten Informationen stammen aus Quellen, welche die Luzerner Kantonalbank AG als zuverlässig erachtet. Trotz sorgfältiger Bearbeitung übernimmt die LUKB keine Garantie für die Richtigkeit und Vollständigkeit dieser Veröffentlichung und der dargestellten Informationen. Die Publikation hat ausschliesslich informativen Charakter und ersetzt keinesfalls die persönliche Beratung durch unsere Kundenberater vor einem allfälligen Anlage- oder anderen Entscheid. Die Informationen können sich jederzeit und ohne vorherige Ankündigung ändern.
    ]
  ]
]
