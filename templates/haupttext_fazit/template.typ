// ============================================================================
// LUKB Morgeninfo — Template "Haupttext & Fazit" (2-spaltig, Typst)
// Pro Kommentar: Linke Spalte (1.45fr) = Haupttext, Rechte Spalte (1fr) = Fazit.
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

#let is-fazit(p) = {
  lower(str(p).trim()).starts-with("fazit:")
}

#let strip-fazit-prefix(p) = {
  let s = str(p).trim()
  if lower(s).starts-with("fazit:") {
    return s.slice(6).trim()
  }
  return s
}

#let render-comment-pair(headline, paragraphs, accent: lukb-cyan, figures: (), captions: (), pub-date: "", chart-path: none) = {
  let main-paras = paragraphs.filter(p => not is-fazit(p))
  let fazit-paras = paragraphs.filter(p => is-fazit(p))

  let build-left-content(col-w) = [
    #let chart-w = 44mm
    #let gutter = 10pt
    #let right-w = col-w - chart-w - gutter
    #if chart-path != none and chart-path != "" and main-paras.len() > 0 and right-w >= 42mm [
      #let p0 = str(main-paras.at(0)).trim()
      #let words = p0.split(" ")
      #let target-h = 27.5mm

      #let lo = 0
      #let hi = words.len()
      #while lo < hi {
        let mid = calc.quo(lo + hi + 1, 2)
        let cand = block(width: right-w)[
          #if headline != "" [
            #block(below: 5pt)[
              #set par(justify: false)
              #text(font: font-heading, size: 10.5pt, weight: "bold", fill: lukb-blue)[#headline]
            ]
          ]
          #words.slice(0, mid).join(" ")
        ]
        if measure(cand).height <= target-h + 2pt {
          lo = mid
        } else {
          hi = mid - 1
        }
      }

      #let top-words = words.slice(0, lo).join(" ")
      #let rest-words = words.slice(lo).join(" ")
      #let exact-h = measure(block(width: right-w)[
        #if headline != "" [
          #block(below: 5pt)[
            #set par(justify: false)
            #text(font: font-heading, size: 10.5pt, weight: "bold", fill: lukb-blue)[#headline]
          ]
        ]
        #top-words
      ]).height

      #grid(
        columns: (chart-w, 1fr),
        column-gutter: gutter,
        align: (left + top, left + top),
        box(
          width: chart-w,
          height: exact-h,
          fill: white,
          stroke: 0.4pt + lukb-border,
          radius: 4pt,
          inset: (x: 4pt, y: 3pt),
        )[
          #align(left + horizon)[#image(chart-path, width: 100%, height: 100%, fit: "contain")]
        ],
        block(width: right-w, height: exact-h, clip: true)[
          #if headline != "" [
            #block(below: 5pt, sticky: true)[
              #set par(justify: false)
              #text(font: font-heading, size: 10.5pt, weight: "bold", fill: lukb-blue)[#headline]
            ]
          ]
          #if top-words != "" [
            #top-words #if rest-words != "" { linebreak(justify: true) }
          ]
        ],
      )
      #if rest-words != "" [
        #v(0.65em, weak: true)
        #rest-words #parbreak()
      ]
      #for p in main-paras.slice(1) [
        #str(p).trim() #parbreak()
      ]
    ] else [
      #if chart-path != none and chart-path != "" [
        #block(
          width: 46mm,
          fill: white,
          stroke: 0.4pt + lukb-border,
          radius: 4pt,
          inset: (x: 5pt, y: 4pt),
          below: 7pt,
          breakable: false,
        )[
          #align(left)[#image(chart-path, width: 100%)]
        ]
      ]
      #if pub-date != "" [
        #text(font: font-body, size: 7.8pt, fill: lukb-muted)[#format-ch-date(pub-date)] \
      ]
      #if headline != "" [
        #block(below: 5pt, sticky: true)[
          #set par(justify: false)
          #text(font: font-heading, size: 10.5pt, weight: "bold", fill: lukb-blue)[
            #headline
          ]
        ]
      ]
      #for p in main-paras [
        #str(p).trim() #parbreak()
      ]
    ]
    #if figures.len() > 0 [
      #for (fidx, fig) in figures.enumerate() [
        #let fig-path = resolve-logo-path(fig)
        #if fig-path != none [
          #block(
            width: 100%,
            fill: white,
            stroke: 0.4pt + lukb-border,
            radius: 3pt,
            inset: 5pt,
            above: 4pt,
            below: 6pt,
            breakable: false,
          )[
            #align(center)[#image(fig-path, width: 100%)]
            #if fidx < captions.len() and captions.at(fidx) != "" [
              #v(2pt)
              #align(center)[#text(font: font-body, size: 7.5pt, fill: lukb-muted)[#captions.at(fidx)]]
            ]
          ]
        ]
      ]
    ]
  ]

  if fazit-paras.len() == 0 {
    layout(avail => context { build-left-content(avail.width) })
  } else {
    let right-content = block(
      width: 100%,
      fill: lukb-surface,
      stroke: (top: 2.5pt + accent, rest: 0.5pt + lukb-border),
      radius: (bottom: 5pt),
      inset: (x: 10pt, y: 8pt),
      breakable: true,
    )[
      #block(below: 4pt, sticky: true)[
        #text(font: font-heading, size: 8pt, weight: "bold", fill: lukb-navy)[
          FAZIT
        ]
      ]
      #set text(font: font-body, size: 9.5pt, fill: lukb-text)
      #set par(justify: true, leading: 0.62em, spacing: 0.7em)
      #for fp in fazit-paras [
        #strip-fazit-prefix(fp) #parbreak()
      ]
    ]

    layout(avail => context {
      let gutter = 16pt
      let usable = avail.width - gutter
      // Dynamische Spaltenbreiten für möglichst gleiche Höhe (38%..72% links)
      let lo = usable * 0.38
      let hi = usable * 0.72
      for _ in range(7) {
        let mid = (lo + hi) / 2
        let h-left = measure(width: mid, build-left-content(mid)).height
        let h-right = measure(width: usable - mid, right-content).height
        if h-left > h-right {
          lo = mid
        } else {
          hi = mid
        }
      }
      let w-left = (lo + hi) / 2
      let w-right = usable - w-left

      grid(
        columns: (w-left, w-right),
        column-gutter: gutter,
        align: (left + top, left + top),
        build-left-content(w-left),
        right-content,
      )
    })
  }
}

#set document(
  title: "LUKB Morgeninfo (Haupttext & Fazit) — " + format-long-date(src.publication_date),
  author: ("LUKB Investment Office",),
)

#set page(
  paper: "a4",
  margin: (top: 20mm, bottom: 16mm, left: 14mm, right: 14mm),
  header-ascent: 6mm,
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
  hyphenate: true,
)

#set par(
  justify: true,
  leading: 0.65em,
  spacing: 0.85em,
)

// Kopfbereich Seite 1
#block(width: 100%, below: 14pt)[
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
      text(font: font-body, size: 8pt, fill: rgb("#CBD5E1"))[
        #companies.len() Anlageinstrumente \
        #macros.len() Makro-Beiträge
      ],
    )
  ]
]

// ============================================================================
// Teil 1: Marktdaten-Tabellen auf Seite 1 (kombiniert mit Haupttext & Fazit)
// ============================================================================
#if market-tables.len() > 0 [
  #let delta-color(s) = {
    let t = str(s).trim()
    if t.starts-with("-") and not t.starts-with("-0.0") { rgb("#B91C1C") }
    else if t.ends-with("%") and not t.starts-with("0.0") and not t.starts-with("-0.0") { rgb("#15803D") }
    else { lukb-text }
  }

  #let render-hf-market(tbl) = {
    block(
      width: 100%,
      fill: white,
      stroke: (top: 1.5pt + lukb-navy, rest: 0.4pt + lukb-border),
      radius: (bottom: 4pt),
      inset: (x: 8pt, y: 5pt),
      breakable: false,
    )[
      #set par(justify: false)
      #set text(font: font-body, size: 7.3pt, fill: lukb-text)
      #table(
        columns: (1fr, auto, auto, auto),
        stroke: (x, y) => if y == 0 { (bottom: 0.6pt + lukb-cyan) } else { (bottom: 0.25pt + lukb-border) },
        inset: (x: 3pt, y: 2pt),
        align: (left, right, right, right),
        table.header(
          text(font: font-heading, size: 7.8pt, weight: "bold", fill: lukb-navy)[#tbl.title],
          text(size: 6.6pt, fill: lukb-muted)[#tbl.value_label],
          text(size: 6.6pt, fill: lukb-muted)[#tbl.change_1d_label],
          text(size: 6.6pt, fill: lukb-muted)[#tbl.change_ytd_label],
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
    column-gutter: 10pt,
    row-gutter: 8pt,
    ..market-tables.map(t => render-hf-market(t)),
  )
  #v(14pt)
]

// ============================================================================
// Teil 2: Anlageinstrumente (Links Haupttext, Rechts Fazit)
// ============================================================================
#if companies.len() > 0 [
  #block(below: 10pt)[
    #set par(justify: false)
    #text(font: font-heading, size: 12pt, weight: "bold", fill: lukb-navy)[
      Anlageinstrumente & Unternehmens-Updates
    ]
    #v(2pt)
    #line(length: 40mm, stroke: 2pt + lukb-cyan)
  ]

  #for (idx, comp) in companies.enumerate() [
    #let r-low = lower(str(comp.rating).trim())
    #let is-fav = r-low == "favorisiert"
    #let is-gut = r-low == "gut"
    #let is-bad = r-low == "mangelhaft"
    #let accent = if is-fav { rgb("#15803D") } else if is-gut { rgb("#D97706") } else if is-bad { rgb("#DC2626") } else { lukb-cyan }
    #let badge-bg = if is-fav { rgb("#ECFDF5") } else if is-gut { rgb("#FEF3C7") } else if is-bad { rgb("#FEF2F2") } else { lukb-blue-50 }
    #let badge-fg = if is-fav { rgb("#166534") } else if is-gut { rgb("#92400E") } else if is-bad { rgb("#991B1B") } else { lukb-navy }
    #let logo-path = resolve-logo-path(comp.at("logo_asset", default: none))

    // Kompakter Unternehmens-Header (sticky mit nachfolgendem Kommentar-Grid)
    #block(
      width: 100%,
      fill: lukb-surface,
      stroke: (left: 3pt + accent, rest: 0.4pt + lukb-border),
      radius: (right: 4pt),
      inset: (x: 11pt, y: 6pt),
      below: 7pt,
      breakable: false,
      sticky: true,
    )[
      #set par(justify: false)
      #grid(
        columns: (1fr, auto),
        align: (left + horizon, right + horizon),
        column-gutter: 10pt,
        [
          #let comp-pub = comp.at("publication_date", default: "")
          #let title-and-meta = [
            #text(font: font-heading, size: 10.5pt, weight: "bold", fill: lukb-navy)[
              #comp.company_name
            ]
            #if comp.isin != "" or comp.price != "" or comp-pub != "" [
              #h(8pt)
              #text(font: font-body, size: 8pt, fill: lukb-muted)[
                #if comp.isin != "" [ISIN: #comp.isin]
                #if comp.isin != "" and comp.price != "" [ · ]
                #if comp.price != "" [Kurs: #comp.price]
                #if (comp.isin != "" or comp.price != "") and comp-pub != "" [ · ]
                #if comp-pub != "" [Datum: #format-ch-date(comp-pub)]
              ]
            ]
          ]
          #if logo-path != none [
            #grid(
              columns: (auto, 1fr),
              column-gutter: 8pt,
              align: (left + horizon, left + horizon),
              [#image(logo-path, height: 9mm, fit: "contain")],
              title-and-meta,
            )
          ] else [
            #title-and-meta
          ]
        ],
        [
          #if comp.rating != "" [
            #box(
              fill: badge-bg,
              stroke: 0.5pt + accent,
              radius: 999pt,
              inset: (x: 8pt, y: 2.5pt),
            )[
              #text(font: font-heading, size: 7.5pt, weight: "bold", fill: badge-fg)[
                Anlagequalität: #comp.rating
              ]
            ]
          ]
        ],
      )
    ]

    #render-comment-pair(
      comp.headline,
      comp.paragraphs,
      accent: accent,
      chart-path: comp.at("chart_asset", default: none),
    )

    #if idx < companies.len() - 1 [
      #v(14pt)
      #line(length: 100%, stroke: 0.4pt + lukb-border)
      #v(12pt)
    ]
  ]
]

// ============================================================================
// Teil 3: Fokus & Makro (Links Haupttext, Rechts Fazit)
// ============================================================================
#if macros.len() > 0 [
  #if companies.len() > 0 [
    #pagebreak(weak: true)
  ]

  #block(below: 10pt)[
    #set par(justify: false)
    #text(font: font-heading, size: 12pt, weight: "bold", fill: lukb-navy)[
      Fokus & Makro — Konjunktur und Politik
    ]
    #v(2pt)
    #line(length: 40mm, stroke: 2pt + lukb-cyan)
  ]

  #for (idx, item) in macros.enumerate() [
    #render-comment-pair(
      item.headline,
      item.paragraphs,
      accent: lukb-cyan,
      figures: item.at("figure_assets", default: ()),
      captions: item.at("figure_captions", default: ()),
      pub-date: item.at("publication_date", default: ""),
    )
    #if idx < macros.len() - 1 [
      #v(14pt)
      #line(length: 100%, stroke: 0.4pt + lukb-border)
      #v(12pt)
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
