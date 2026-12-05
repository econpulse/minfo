// ============================================================================
// LUKB Morgeninfo — Template "Dreispaltig" (Finanzzeitungs-Layout, Typst)
// Kompaktes dreispaltiges Layout auf A4 Hochformat im LUKB Corporate Design.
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

#let render-paragraph(p, accent: lukb-cyan) = {
  let trimmed = str(p).trim()
  if trimmed.starts-with("Fazit:") {
    let rest = trimmed.slice(6).trim()
    block(
      width: 100%,
      fill: lukb-surface,
      stroke: (left: 1.8pt + accent, rest: 0.4pt + lukb-border),
      radius: (right: 3pt),
      inset: (x: 6pt, y: 5pt),
      above: 7pt,
      below: 6pt,
      breakable: true,
    )[
      #text(font: font-heading, weight: "bold", fill: lukb-navy, size: 9.5pt)[Fazit: ]
      #text(font: font-body, fill: lukb-text, size: 9.5pt)[#rest]
    ]
  } else {
    [#trimmed #parbreak()]
  }
}

#set document(
  title: "LUKB Morgeninfo (Dreispaltig) — " + format-long-date(src.publication_date),
  author: ("LUKB Investment Office",),
)

#set page(
  paper: "a4",
  margin: (top: 17mm, bottom: 14mm, left: 10mm, right: 10mm),
  header-ascent: 5mm,
  header: context {
    if counter(page).get().first() > 1 [
      #set text(font: font-body, size: 7pt, fill: lukb-muted)
      #grid(
        columns: (auto, 1fr),
        align: (left + horizon, right + horizon),
        image("/LUKB-Logo.svg", width: 22mm),
        [LUKB Morgeninfo · #format-long-date(src.publication_date)],
      )
      #v(2pt)
      #line(length: 100%, stroke: 0.5pt + lukb-border)
    ]
  },
  footer-descent: 4mm,
  footer: context {
    set text(font: font-body, size: 7pt, fill: lukb-muted)
    line(length: 100%, stroke: 0.5pt + lukb-border)
    v(3pt)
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
)

#set par(
  justify: true,
  leading: 0.65em,
  spacing: 0.85em,
)

// Kopfbereich Seite 1 (Kompakter Zeitungskopf)
#block(width: 100%, below: 20pt)[
  #grid(
    columns: (auto, 1fr),
    align: (left + horizon, right + horizon),
    image("/LUKB-Logo.svg", width: 34mm),
    text(font: font-heading, size: 7.5pt, fill: lukb-muted)[FINANZANALYSE · TAGESAUSGABE · #format-ch-date(src.publication_date)],
  )
  #v(5pt)
  #block(
    width: 100%,
    fill: lukb-navy,
    radius: 4pt,
    inset: (x: 12pt, y: 9pt),
    stroke: (bottom: 2.5pt + lukb-cyan),
  )[
    #set par(justify: false)
    #grid(
      columns: (1fr, auto),
      align: (left + horizon, right + horizon),
      [
        #text(font: font-heading, size: 7.5pt, fill: lukb-blue-50)[
          MORGENINFO · #upper(format-long-date(src.publication_date))
        ] \
        #text(font: font-heading, size: 14.5pt, weight: "bold", fill: white)[
          Aktuelle Informationen aus der Finanzanalyse
        ]
      ],
      text(font: font-body, size: 7.5pt, fill: rgb("#CBD5E1"))[
        #companies.len() Anlageinstrumente · #macros.len() Makro-Beiträge
      ],
    )
  ]
]

// Teil 1: Kompakte Marktdaten-Tabellen auf Seite 1 (kombiniert mit 3-Spalten-Teil 2)
#if market-tables.len() > 0 [
  #let delta-color(s) = {
    let t = str(s).trim()
    if t.starts-with("-") and not t.starts-with("-0.0") { rgb("#B91C1C") }
    else if t.ends-with("%") and not t.starts-with("0.0") and not t.starts-with("-0.0") { rgb("#15803D") }
    else { lukb-text }
  }

  #let render-compact-market(tbl) = {
    block(
      width: 100%,
      fill: lukb-surface,
      stroke: (top: 1.5pt + lukb-navy, rest: 0.4pt + lukb-border),
      radius: (bottom: 3pt),
      inset: (x: 6pt, y: 4pt),
      breakable: false,
    )[
      #set par(justify: false)
      #set text(font: font-body, size: 7pt, fill: lukb-text)
      #table(
        columns: (1fr, auto, auto, auto),
        stroke: (x, y) => if y == 0 { (bottom: 0.5pt + lukb-cyan) } else { (bottom: 0.25pt + lukb-border) },
        inset: (x: 2pt, y: 1.8pt),
        align: (left, right, right, right),
        table.header(
          text(font: font-heading, size: 7.5pt, weight: "bold", fill: lukb-navy)[#tbl.title],
          text(size: 6.3pt, fill: lukb-muted)[#tbl.value_label],
          text(size: 6.3pt, fill: lukb-muted)[#tbl.change_1d_label],
          text(size: 6.3pt, fill: lukb-muted)[#tbl.change_ytd_label],
        ),
        ..tbl.rows.map(r => (
          [#r.instrument],
          text(weight: "semibold")[#r.value],
          text(fill: delta-color(r.change_1d))[#r.change_1d],
          text(fill: delta-color(r.change_ytd))[#r.change_ytd],
        )).flatten(),
      )
    ]
  }

  #grid(
    columns: (1fr, 1fr),
    column-gutter: 8pt,
    row-gutter: 6pt,
    ..market-tables.map(t => render-compact-market(t)),
  )
  #v(14pt)
]

// Teil 2: Anlageinstrumente (3-spaltig)
#if companies.len() > 0 [
  #block(below: 10pt)[
    #set par(justify: false)
    #text(font: font-heading, size: 10.5pt, weight: "bold", fill: lukb-navy)[
      Anlageinstrumente & Unternehmens-Updates
    ]
    #v(2pt)
    #line(length: 34mm, stroke: 1.8pt + lukb-cyan)
  ]

  #columns(3, gutter: 12pt)[
    #for (idx, comp) in companies.enumerate() [
      #let r-low = lower(str(comp.rating).trim())
      #let is-fav = r-low == "favorisiert"
      #let is-gut = r-low == "gut"
      #let is-bad = r-low == "mangelhaft"
      #let accent = if is-fav { rgb("#15803D") } else if is-gut { rgb("#D97706") } else if is-bad { rgb("#DC2626") } else { lukb-cyan }
      #let badge-bg = if is-fav { rgb("#ECFDF5") } else if is-gut { rgb("#FEF3C7") } else if is-bad { rgb("#FEF2F2") } else { lukb-blue-50 }
      #let badge-fg = if is-fav { rgb("#166534") } else if is-gut { rgb("#92400E") } else if is-bad { rgb("#991B1B") } else { lukb-navy }
      #let logo-path = resolve-logo-path(comp.at("logo_asset", default: none))

      #block(
        width: 100%,
        fill: lukb-surface,
        stroke: (left: 2pt + accent, rest: 0.4pt + lukb-border),
        radius: (right: 3pt),
        inset: (x: 7pt, y: 5pt),
        below: 5pt,
        breakable: false,
        sticky: true,
      )[
        #set par(justify: false, spacing: 0.25em)
        #if logo-path != none [
          #image(logo-path, height: 6.5mm, fit: "contain")
          #v(2pt)
        ]
        #grid(
          columns: (1fr, auto),
          align: (left + top, right + top),
          column-gutter: 4pt,
          text(font: font-heading, size: 10.2pt, weight: "bold", fill: lukb-navy)[#comp.company_name],
          if comp.rating != "" {
            box(fill: badge-bg, stroke: 0.4pt + accent, radius: 999pt, inset: (x: 5pt, y: 1.5pt))[
              #text(font: font-heading, size: 7.2pt, weight: "bold", fill: badge-fg)[#comp.rating]
            ]
          },
        )
        #let comp-pub = comp.at("publication_date", default: "")
        #if comp.isin != "" or comp.price != "" or comp-pub != "" [
          #v(1pt)
          #text(font: font-body, size: 7.5pt, fill: lukb-muted)[
            #if comp.isin != "" [#comp.isin]
            #if comp.isin != "" and comp.price != "" [ · ]
            #if comp.price != "" [#comp.price]
            #if (comp.isin != "" or comp.price != "") and comp-pub != "" [ · ]
            #if comp-pub != "" [#format-ch-date(comp-pub)]
          ]
        ]
      ]

      #let chart-path = comp.at("chart_asset", default: none)
      #if chart-path != none and chart-path != "" [
        #block(
          width: 100%,
          fill: white,
          stroke: 0.4pt + lukb-border,
          radius: 3pt,
          inset: (x: 4pt, y: 3pt),
          below: 6pt,
          breakable: false,
        )[
          #align(left)[#image(chart-path, width: 100%, height: 29mm, fit: "contain")]
        ]
      ]

      #if comp.headline != "" [
        #block(below: 3pt, sticky: true)[
          #set par(justify: false)
          #text(font: font-heading, size: 10.2pt, weight: "bold", fill: lukb-blue)[
            #comp.headline
          ]
        ]
      ]

      #for p in comp.paragraphs [
        #render-paragraph(p, accent: accent)
      ]

      #if idx < companies.len() - 1 [
        #v(14pt)
        #line(length: 100%, stroke: 0.4pt + lukb-border)
        #v(14pt)
      ]
    ]
  ]
]

// Teil 3: Fokus & Makro (3-spaltig)
#if macros.len() > 0 [
  #if companies.len() > 0 [
    #pagebreak(weak: true)
  ]

  #block(below: 6pt)[
    #set par(justify: false)
    #text(font: font-heading, size: 10.5pt, weight: "bold", fill: lukb-navy)[
      Fokus & Makro — Konjunktur und Politik
    ]
    #v(2pt)
    #line(length: 34mm, stroke: 1.8pt + lukb-cyan)
  ]

  #columns(3, gutter: 12pt)[
    #for (idx, item) in macros.enumerate() [
      #let item-pub = item.at("publication_date", default: "")
      #if item-pub != "" [
        #text(font: font-body, size: 7.2pt, fill: lukb-muted)[#format-ch-date(item-pub)] \
      ]
      #if item.headline != "" [
        #block(below: 3pt, sticky: true)[
          #set par(justify: false)
          #text(font: font-heading, size: 10.2pt, weight: "bold", fill: lukb-blue)[
            #item.headline
          ]
        ]
      ]
      #let body-paras = item.paragraphs.filter(p => not str(p).trim().starts-with("Fazit:"))
      #let fazit-paras = item.paragraphs.filter(p => str(p).trim().starts-with("Fazit:"))
      #let figs = item.at("figure_assets", default: ())
      #let caps = item.at("figure_captions", default: ())
      #for p in body-paras [
        #render-paragraph(p, accent: lukb-cyan)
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
              inset: 4pt,
              above: 4pt,
              below: 6pt,
              breakable: false,
            )[
              #align(center)[#image(fig-path, width: 100%)]
              #if fidx < caps.len() and caps.at(fidx) != "" [
                #v(2pt)
                #align(center)[#text(font: font-body, size: 7pt, fill: lukb-muted)[#caps.at(fidx)]]
              ]
            ]
          ]
        ]
      ]
      #for p in fazit-paras [
        #render-paragraph(p, accent: lukb-cyan)
      ]
      #if idx < macros.len() - 1 [
        #v(16pt)
      ]
    ]
  ]

  #v(1fr)
  #block(
    width: 100%,
    fill: lukb-surface,
    stroke: 0.4pt + lukb-border,
    radius: 3pt,
    inset: 7pt,
    breakable: false,
    above: 8pt,
  )[
    #set par(justify: false, leading: 0.42em, spacing: 0.3em)
    #text(font: font-heading, size: 6.8pt, weight: "bold", fill: lukb-navy)[
      Beratungscenter: Tel. +41 (0) 844 822 811 · info\@lukb.ch · lukb.ch · Luzerner Kantonalbank AG, Pilatusstrasse 12, 6003 Luzern
    ] \
    #text(font: font-body, size: 5.5pt, fill: lukb-muted)[
      Die in diesem Dokument verwendeten Informationen stammen aus Quellen, welche die Luzerner Kantonalbank AG als zuverlässig erachtet. Trotz sorgfältiger Bearbeitung übernimmt die LUKB keine Garantie für die Richtigkeit und Vollständigkeit dieser Veröffentlichung und der dargestellten Informationen. Die Publikation hat ausschliesslich informativen Charakter und ersetzt keinesfalls die persönliche Beratung durch unsere Kundenberater vor einem allfälligen Anlage- oder anderen Entscheid. Die Informationen können sich jederzeit und ohne vorherige Ankündigung ändern.
    ]
  ]
]
