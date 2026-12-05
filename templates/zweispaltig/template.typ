// ============================================================================
// LUKB Morgeninfo — Template "Zweispaltig" (Magazin-/Briefing-Layout, Typst)
// Kompaktes zweispaltiges Editorial-Layout im LUKB Corporate Design:
//   - Navy (#002855), Blue (#005A9C), Cyan (#009FE3), Gold (#C59B27)
//   - Durchlaufender 2-Spalten-Satz für Teil 2 und Teil 3
// ============================================================================

#let payload = json(bytes(sys.inputs.at("morgeninfo_json")))
#let src = payload.source
#let market-tables = payload.at("part1_market_tables", default: ())
#let companies = payload.part2_companies
#let macros = payload.part3_macro_news

// LUKB Corporate Design Farbpalette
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
      stroke: (left: 2.2pt + accent, rest: 0.4pt + lukb-border),
      radius: (right: 4pt),
      inset: (x: 11pt, y: 9pt),
      above: 14pt,
      below: 12pt,
      breakable: true,
    )[
      #set par(leading: 0.68em)
      #text(font: font-heading, weight: "bold", fill: lukb-navy, size: 9.5pt)[Fazit: ]
      #text(font: font-body, fill: lukb-text, size: 9.5pt)[#rest]
    ]
  } else {
    [#trimmed #parbreak()]
  }
}

#set document(
  title: "LUKB Morgeninfo (Zweispaltig) — " + format-long-date(src.publication_date),
  author: ("LUKB Investment Office",),
)

#set page(
  paper: "a4",
  margin: (top: 22mm, bottom: 18mm, left: 15mm, right: 15mm),
  header-ascent: 7mm,
  header: context {
    if counter(page).get().first() > 1 [
      #set text(font: font-body, size: 7.5pt, fill: lukb-muted)
      #grid(
        columns: (auto, 1fr),
        align: (left + horizon, right + horizon),
        image("/LUKB-Logo.svg", width: 26mm),
        [LUKB Morgeninfo · #format-long-date(src.publication_date)],
      )
      #v(3pt)
      #line(length: 100%, stroke: 0.5pt + lukb-border)
    ]
  },
  footer-descent: 5mm,
  footer: context {
    set text(font: font-body, size: 7.5pt, fill: lukb-muted)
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
  leading: 0.72em,
  spacing: 1.05em,
)

// ============================================================================
// Kopfbereich Seite 1
// ============================================================================
#block(width: 100%, below: 18pt)[
  #grid(
    columns: (auto, 1fr),
    align: (left + horizon, right + horizon),
    image("/LUKB-Logo.svg", width: 38mm),
    text(font: font-heading, size: 8pt, fill: lukb-muted)[FINANZANALYSE · TAGESBRIEFING],
  )
  #v(6pt)
  #block(
    width: 100%,
    fill: lukb-navy,
    radius: 5pt,
    inset: (x: 14pt, y: 11pt),
    stroke: (bottom: 2.5pt + lukb-cyan),
  )[
    #set par(justify: false)
    #grid(
      columns: (1fr, auto),
      align: (left + horizon, right + horizon),
      [
        #text(font: font-heading, size: 8pt, fill: lukb-blue-50)[
          MORGENINFO · #upper(format-long-date(src.publication_date))
        ] \
        #v(2pt)
        #text(font: font-heading, size: 16pt, weight: "bold", fill: white)[
          Aktuelle Informationen aus der Finanzanalyse
        ]
      ],
      [
        #text(font: font-body, size: 8pt, fill: rgb("#CBD5E1"))[
          #companies.len() Anlageinstrumente \
          #macros.len() Makro-Beiträge
        ]
      ],
    )
  ]
]

// ============================================================================
// Teil 1: Marktdaten-Überblick auf Seite 1 (kombiniert mit 2-Spalten-Teil 2)
// ============================================================================
#if market-tables.len() > 0 [
  #let delta-color(s) = {
    let t = str(s).trim()
    if t.starts-with("-") and not t.starts-with("-0.0") { rgb("#B91C1C") }
    else if t.ends-with("%") and not t.starts-with("0.0") and not t.starts-with("-0.0") { rgb("#15803D") }
    else { lukb-text }
  }

  #let render-market-card(tbl) = {
    block(
      width: 100%,
      fill: lukb-surface,
      stroke: (left: 2pt + lukb-cyan, rest: 0.4pt + lukb-border),
      radius: (right: 4pt),
      inset: (x: 7pt, y: 5pt),
      breakable: false,
    )[
      #set par(justify: false)
      #set text(font: font-body, size: 7.2pt, fill: lukb-text)
      #table(
        columns: (1fr, auto, auto, auto),
        stroke: (x, y) => if y == 0 { (bottom: 0.6pt + lukb-navy) } else { (bottom: 0.25pt + lukb-border) },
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
          text(weight: "semibold")[#r.value],
          text(fill: delta-color(r.change_1d))[#r.change_1d],
          text(fill: delta-color(r.change_ytd))[#r.change_ytd],
        )).flatten(),
      )
    ]
  }

  #grid(
    columns: (1fr, 1fr),
    column-gutter: 12pt,
    row-gutter: 8pt,
    ..market-tables.map(t => render-market-card(t)),
  )
  #v(14pt)
]

// ============================================================================
// Teil 2: Anlageinstrumente (2-spaltig durchlaufend)
// ============================================================================
#if companies.len() > 0 [
  #block(below: 14pt)[
    #set par(justify: false)
    #text(font: font-heading, size: 12pt, weight: "bold", fill: lukb-navy)[
      Anlageinstrumente & Unternehmens-Updates
    ]
    #v(3pt)
    #line(length: 40mm, stroke: 2pt + lukb-cyan)
  ]

  #columns(2, gutter: 24pt)[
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
        stroke: (left: 2.5pt + accent, rest: 0.4pt + lukb-border),
        radius: (right: 4pt),
        inset: (x: 10pt, y: 8pt),
        below: 10pt,
        breakable: false,
        sticky: true,
      )[
        #set par(justify: false, spacing: 0.3em)
        #grid(
          columns: (1fr, auto),
          align: (left + top, right + top),
          column-gutter: 6pt,
          [
            #if logo-path != none [
              #box(baseline: 20%, inset: (right: 6pt))[
                #image(logo-path, height: 8mm, fit: "contain")
              ]
            ]
            #text(font: font-heading, size: 10.5pt, weight: "bold", fill: lukb-navy)[
              #comp.company_name
            ]
          ],
          [
            #if comp.rating != "" [
              #box(
                fill: badge-bg,
                stroke: 0.5pt + accent,
                radius: 999pt,
                inset: (x: 7pt, y: 3pt),
              )[
                #text(font: font-heading, size: 7.5pt, weight: "bold", fill: badge-fg)[
                  #comp.rating
                ]
              ]
            ]
          ],
        )
        #let comp-pub = comp.at("publication_date", default: "")
        #if comp.isin != "" or comp.price != "" or comp-pub != "" [
          #v(2pt)
          #text(font: font-body, size: 8pt, fill: lukb-muted)[
            #if comp.isin != "" [#comp.isin]
            #if comp.isin != "" and comp.price != "" [ · ]
            #if comp.price != "" [#comp.price]
            #if (comp.isin != "" or comp.price != "") and comp-pub != "" [ · ]
            #if comp-pub != "" [#format-ch-date(comp-pub)]
          ]
        ]
      ]

      #let chart-path = comp.at("chart_asset", default: none)
      #let has-chart = chart-path != none and chart-path != ""
      #let first-is-body = comp.paragraphs.len() > 0 and not str(comp.paragraphs.at(0)).trim().starts-with("Fazit:")

      #if has-chart and first-is-body [
        #let chart-w = 43mm
        #let gutter = 8pt
        #let chart-box = box(
          width: chart-w,
          fill: white,
          stroke: 0.4pt + lukb-border,
          radius: 3pt,
          inset: (x: 4pt, y: 3pt),
        )[
          #image(chart-path, width: 100%)
        ]
        #let p0 = str(comp.paragraphs.at(0)).trim()
        #let words = p0.split(" ")

        #layout(avail => context {
          let right-w = avail.width - chart-w - gutter
          let chart-h = measure(chart-box).height
          let lo = 0
          let hi = words.len()
          while lo < hi {
            let mid = calc.quo(lo + hi + 1, 2)
            let candidate = {
              set par(justify: false)
              block(width: right-w)[
                #if comp.headline != "" [
                  #block(below: 5pt)[
                    #text(font: font-heading, size: 10.4pt, weight: "bold", fill: lukb-blue)[#comp.headline]
                  ]
                ]
                #words.slice(0, mid).join(" ")
              ]
            }
            if measure(candidate).height <= chart-h + 2pt {
              lo = mid
            } else {
              hi = mid - 1
            }
          }
          let top-words = words.slice(0, lo).join(" ")
          let rest-words = words.slice(lo).join(" ")

          grid(
            columns: (chart-w, 1fr),
            column-gutter: gutter,
            align: (left + top, left + top),
            chart-box,
            [
              #if comp.headline != "" [
                #block(below: 5pt, sticky: true)[
                  #set par(justify: false)
                  #text(font: font-heading, size: 10.4pt, weight: "bold", fill: lukb-blue)[#comp.headline]
                ]
              ]
              #if top-words != "" [
                #set par(justify: false)
                #top-words
              ]
            ],
          )
          if rest-words != "" [
            #v(0.25em)
            #rest-words #parbreak()
          ]
        })

        #for p in comp.paragraphs.slice(1) [
          #render-paragraph(p, accent: accent)
        ]
      ] else [
        #if has-chart [
          #block(
            width: 43mm,
            fill: white,
            stroke: 0.4pt + lukb-border,
            radius: 3pt,
            inset: (x: 4pt, y: 3pt),
            below: 8pt,
            breakable: false,
          )[
            #image(chart-path, width: 100%)
          ]
        ]

        #if comp.headline != "" [
          #block(below: 7pt, sticky: true)[
            #set par(justify: false)
            #text(font: font-heading, size: 10.4pt, weight: "bold", fill: lukb-blue)[
              #comp.headline
            ]
          ]
        ]

        #for p in comp.paragraphs [
          #render-paragraph(p, accent: accent)
        ]
      ]

      #if idx < companies.len() - 1 [
        #v(14pt)
        #line(length: 100%, stroke: 0.4pt + lukb-border)
        #v(16pt)
      ]
    ]
  ]
]

// ============================================================================
// Teil 3: Fokus & Makro (2-spaltig)
// ============================================================================
#if macros.len() > 0 [
  #if companies.len() > 0 [
    #pagebreak(weak: true)
  ]

  #block(below: 12pt)[
    #set par(justify: false)
    #text(font: font-heading, size: 12pt, weight: "bold", fill: lukb-navy)[
      Fokus & Makro — Konjunktur und Politik
    ]
    #v(3pt)
    #line(length: 40mm, stroke: 2pt + lukb-cyan)
  ]

  #columns(2, gutter: 24pt)[
    #for (idx, item) in macros.enumerate() [
      #let item-pub = item.at("publication_date", default: "")
      #if item-pub != "" [
        #text(font: font-body, size: 7.8pt, fill: lukb-muted)[#format-ch-date(item-pub)] \
      ]
      #if item.headline != "" [
        #block(below: 4pt, sticky: true)[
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
              inset: 5pt,
              above: 4pt,
              below: 8pt,
              breakable: false,
            )[
              #align(center)[#image(fig-path, width: 100%)]
              #if fidx < caps.len() and caps.at(fidx) != "" [
                #v(2pt)
                #align(center)[#text(font: font-body, size: 7.5pt, fill: lukb-muted)[#caps.at(fidx)]]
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
    radius: 4pt,
    inset: 8pt,
    breakable: false,
    above: 10pt,
  )[
    #set par(justify: false, leading: 0.45em, spacing: 0.35em)
    #text(font: font-heading, size: 7pt, weight: "bold", fill: lukb-navy)[
      Beratungscenter: Tel. +41 (0) 844 822 811 · info\@lukb.ch · lukb.ch · Luzerner Kantonalbank AG, Pilatusstrasse 12, 6003 Luzern
    ] \
    #text(font: font-body, size: 5.8pt, fill: lukb-muted)[
      Die in diesem Dokument verwendeten Informationen stammen aus Quellen, welche die Luzerner Kantonalbank AG als zuverlässig erachtet. Trotz sorgfältiger Bearbeitung übernimmt die LUKB keine Garantie für die Richtigkeit und Vollständigkeit dieser Veröffentlichung und der dargestellten Informationen. Die Publikation hat ausschliesslich informativen Charakter und ersetzt keinesfalls die persönliche Beratung durch unsere Kundenberater vor einem allfälligen Anlage- oder anderen Entscheid. Die Informationen können sich jederzeit und ohne vorherige Ankündigung ändern.
    ]
  ]
]
