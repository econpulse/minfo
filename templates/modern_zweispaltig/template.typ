// ============================================================================
// LUKB Morgeninfo — Template "Modern Executive Zweispaltig" (Typst)
// Orientiert an den LUKB Article-Editor Design-Prinzipien:
//   - Corporate Design: Navy (#002855), Blue (#005A9C), Cyan (#009FE3), Gold (#C59B27)
//   - Klare Hierarchie, Rating-Badges, Fazit-Callouts, moderner Fussbereich
// ============================================================================

#let payload = json(bytes(sys.inputs.at("morgeninfo_json")))
#let hl-terms = payload.at("highlight_terms", default: ())
#show: body => if hl-terms.len() > 0 { show regex("(?i)(" + hl-terms.join("|") + ")"): it => highlight(fill: rgb("#FDE047"), text(fill: rgb("#111827"), it)); body } else { body }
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

// Schriften gemäss LUKB Corporate Design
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

#let render-balanced-two-col(body, gutter: 18pt) = {
  layout(avail => context {
    let col-w = (avail.width - gutter) / 2
    let single-h = measure(width: col-w, body).height
    if single-h <= 14pt {
      columns(2, gutter: gutter)[#body]
    } else if single-h > 420mm {
      // Sehr langer Text über mehrere Seiten: regulärer Spaltenfluss
      columns(2, gutter: gutter)[#body]
    } else {
      let balanced-h = single-h * 0.54 + 8pt
      block(width: avail.width, height: balanced-h, breakable: single-h > 80mm)[#columns(2, gutter: gutter)[#body]]
    }
  })
}

#let render-two-col-fazit(fazit-paras, accent: lukb-cyan) = {
  if fazit-paras.len() > 0 {
    layout(avail => context {
      let col-w = (avail.width - 20pt - 18pt) / 2
      let fazit-body = [
        #for (fidx, p) in fazit-paras.enumerate() [
          #let trimmed = str(p).trim()
          #let rest = if lower(trimmed).starts-with("fazit:") { trimmed.slice(6).trim() } else { trimmed }
          #if fidx == 0 [
            #text(font: font-heading, weight: "bold", fill: lukb-navy, size: 9.5pt)[Fazit: ]
          ]
          #text(font: font-body, fill: lukb-text, size: 9.5pt)[#rest] #parbreak()
        ]
      ]
      let single-h = measure(width: col-w, fazit-body).height
      block(
        width: 100%,
        fill: lukb-surface,
        stroke: (left: 2.5pt + accent, rest: 0.5pt + lukb-border),
        radius: (right: 4pt),
        inset: (x: 10pt, y: 8pt),
        above: 8pt,
        below: 6pt,
        breakable: single-h > 130mm,
      )[
        #render-balanced-two-col(fazit-body, gutter: 18pt)
      ]
    })
  }
}

#set document(
  title: "LUKB Morgeninfo — " + format-long-date(src.publication_date),
  author: ("LUKB Investment Office",),
)

#set page(
  paper: "a4",
  margin: (top: 22mm, bottom: 18mm, left: 15mm, right: 15mm),
  header-ascent: 7mm,
  header: context {
    if counter(page).get().first() > 1 [
      #set text(font: font-body, size: 8pt, fill: lukb-muted)
      #grid(
        columns: (auto, 1fr),
        align: (left + horizon, right + horizon),
        image("/LUKB-Logo.svg", width: 28mm),
        [LUKB Morgeninfo · #format-long-date(src.publication_date)],
      )
      #v(3pt)
      #line(length: 100%, stroke: 0.5pt + lukb-border)
    ]
  },
  footer-descent: 6mm,
  footer: context {
    set text(font: font-body, size: 7.5pt, fill: lukb-muted)
    line(length: 100%, stroke: 0.5pt + lukb-border)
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
  leading: 0.68em,
  spacing: 0.9em,
)

// ============================================================================
// Moderner Kopfbereich (Seite 1)
// ============================================================================
#block(width: 100%, below: 14pt)[
  #grid(
    columns: (auto, 1fr),
    align: (left + horizon, right + horizon),
    image("/LUKB-Logo.svg", width: 40mm),
    text(font: font-heading, size: 8.5pt, fill: lukb-muted)[FINANZANALYSE · TAGESBRIEFING],
  )
  #v(8pt)
  #block(
    width: 100%,
    fill: lukb-navy,
    radius: 6pt,
    inset: (x: 16pt, y: 14pt),
    stroke: (bottom: 3pt + lukb-cyan),
  )[
    #set par(justify: false)
    #text(font: font-heading, size: 8.5pt, fill: lukb-blue-50)[
      MORGENINFO · #upper(format-long-date(src.publication_date))
    ] \
    #v(3pt)
    #text(font: font-heading, size: 18pt, weight: "bold", fill: white)[
      Aktuelle Informationen aus der Finanzanalyse
    ]
    #v(6pt)
    #text(font: font-body, size: 8.5pt, fill: rgb("#CBD5E1"))[
      #companies.len() Anlageinstrumente · #macros.len() Makro- & Fokus-Beiträge
    ]
  ]
]

// ============================================================================
// Teil 1: Kompakte Marktdaten-Karten auf Seite 1 (kombiniert mit Teil 2)
// ============================================================================
#if market-tables.len() > 0 [
  #let delta-color(s) = {
    let t = str(s).trim()
    if t.starts-with("-") and not t.starts-with("-0.0") { rgb("#B91C1C") }
    else if t.ends-with("%") and not t.starts-with("0.0") and not t.starts-with("-0.0") { rgb("#15803D") }
    else { lukb-text }
  }

  #let render-modern-market-card(tbl) = {
    block(
      width: 100%,
      fill: white,
      stroke: (top: 1.5pt + lukb-navy, rest: 0.4pt + lukb-border),
      radius: (bottom: 4pt),
      inset: (x: 8pt, y: 6pt),
      breakable: false,
    )[
      #set par(justify: false)
      #set text(font: font-body, size: 7.4pt, fill: lukb-text)
      #table(
        columns: (1fr, auto, auto, auto),
        stroke: (x, y) => if y == 0 { (bottom: 0.6pt + lukb-cyan) } else { (bottom: 0.3pt + lukb-border) },
        inset: (x: 3pt, y: 2.2pt),
        align: (left, right, right, right),
        table.header(
          text(font: font-heading, size: 8pt, weight: "bold", fill: lukb-navy)[#tbl.title],
          text(size: 6.8pt, fill: lukb-muted)[#tbl.value_label],
          text(size: 6.8pt, fill: lukb-muted)[#tbl.change_1d_label],
          text(size: 6.8pt, fill: lukb-muted)[#tbl.change_ytd_label],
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
    row-gutter: 8pt,
    ..market-tables.map(t => render-modern-market-card(t)),
  )
  #v(14pt)
]

// ============================================================================
// Teil 2: Anlageinstrumente
// ============================================================================
#if companies.len() > 0 [
  #block(below: 10pt)[
    #set par(justify: false)
    #text(font: font-heading, size: 12.5pt, weight: "bold", fill: lukb-navy)[
      Anlageinstrumente & Unternehmens-Updates
    ]
    #v(3pt)
    #line(length: 42mm, stroke: 2pt + lukb-cyan)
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
    #let chart-path = comp.at("chart_asset", default: none)
    #let has-chart = chart-path != none and chart-path != ""

    // Kompakter Meta-Header pro Unternehmen (zusammengehalten mit Headline)
    #let header-card = block(
      width: 100%,
      fill: lukb-surface,
      stroke: (left: 3pt + accent, rest: 0.5pt + lukb-border),
      radius: (right: 5pt),
      inset: (x: 12pt, y: if has-chart { 6.5pt } else { 9pt }),
      below: 8pt,
      breakable: false,
      sticky: true,
    )[
      #set par(justify: false)
      #let comp-pub = comp.at("publication_date", default: "")
      #let info-lines = (
        text(font: font-heading, size: 11pt, weight: "bold", fill: lukb-navy)[#comp.company_name],
      )
      #if comp.isin != "" {
        info-lines.push(text(font: font-body, size: 8.5pt, fill: lukb-muted)[ISIN: #comp.isin])
      }
      #if comp.price != "" {
        info-lines.push(text(font: font-body, size: 8.5pt, fill: lukb-muted)[Kurs: #comp.price])
      }
      #if comp-pub != "" {
        info-lines.push(text(font: font-body, size: 8.5pt, fill: lukb-muted)[Datum: #format-ch-date(comp-pub)])
      }
      #let text-info = stack(dir: ttb, spacing: 2.5pt, ..info-lines)
      #let left-info = [
        #if logo-path != none [
          #grid(
            columns: (auto, auto),
            column-gutter: 10pt,
            align: (left + horizon, left + horizon),
            text-info,
            [#image(logo-path, height: 10mm, fit: "contain")],
          )
        ] else [
          #text-info
        ]
      ]
      #let right-badge = [
        #if comp.rating != "" [
          #box(
            fill: badge-bg,
            stroke: 0.6pt + accent,
            radius: 999pt,
            inset: (x: 9pt, y: 4pt),
          )[
            #text(font: font-heading, size: 8pt, weight: "bold", fill: badge-fg)[
              Anlagequalität: #comp.rating
            ]
          ]
        ]
      ]

      #if has-chart [
        #grid(
          columns: (1fr, auto, auto),
          align: (left + horizon, center + horizon, right + horizon),
          column-gutter: 12pt,
          left-info,
          right-badge,
          box(
            width: 34mm,
            fill: white,
            stroke: 0.4pt + lukb-border,
            radius: 3pt,
            inset: (x: 3.5pt, y: 2.5pt),
          )[
            #align(left)[#image(chart-path, width: 100%)]
          ],
        )
      ] else [
        #grid(
          columns: (1fr, auto),
          align: (left + horizon, right + horizon),
          column-gutter: 10pt,
          left-info,
          right-badge,
        )
      ]
    ]

    #header-card

    #let body-paras = comp.paragraphs.filter(p => not lower(str(p).trim()).starts-with("fazit:"))
    #let fazit-paras = comp.paragraphs.filter(p => lower(str(p).trim()).starts-with("fazit:"))

    #if comp.headline != "" [
      #block(below: 5pt, sticky: true)[
        #set par(justify: false)
        #text(font: font-heading, size: 10.5pt, weight: "bold", fill: lukb-blue)[
          #comp.headline
        ]
      ]
    ]

    #if body-paras.len() > 0 [
      #render-balanced-two-col([
        #for p in body-paras [
          #str(p).trim() #parbreak()
        ]
      ], gutter: 18pt)
    ]

    #render-two-col-fazit(fazit-paras, accent: accent)

    #if idx < companies.len() - 1 [
      #v(26pt, weak: true)
    ]
  ]
]

// ============================================================================
// Teil 3: Fokus und Makro
// ============================================================================
#if macros.len() > 0 [
  #if companies.len() > 0 [
    #pagebreak(weak: true)
  ]

  #block(below: 12pt)[
    #set par(justify: false)
    #text(font: font-heading, size: 12.5pt, weight: "bold", fill: lukb-navy)[
      Fokus & Makro — Konjunktur und Politik
    ]
    #v(3pt)
    #line(length: 42mm, stroke: 2pt + lukb-cyan)
  ]

  #let left-items = macros.filter(m => m.column == "left")
  #let right-items = macros.filter(m => m.column == "right")

  #let render-macro-column(items) = {
    for (idx, item) in items.enumerate() [
      #let item-pub = item.at("publication_date", default: "")
      #if item-pub != "" [
        #text(font: font-body, size: 7.8pt, fill: lukb-muted)[#format-ch-date(item-pub)] \
      ]
      #if item.headline != "" [
        #block(below: 5pt, sticky: true)[
          #set par(justify: false)
          #text(font: font-heading, size: 10.5pt, weight: "bold", fill: lukb-blue)[
            #item.headline
          ]
        ]
      ]
      #let body-paras = item.paragraphs.filter(p => not lower(str(p).trim()).starts-with("fazit:"))
      #let fazit-paras = item.paragraphs.filter(p => lower(str(p).trim()).starts-with("fazit:"))
      #let figs = item.at("figure_assets", default: ())
      #let caps = item.at("figure_captions", default: ())
      #if body-paras.len() > 0 [
        #render-balanced-two-col([
          #for p in body-paras [
            #str(p).trim() #parbreak()
          ]
        ], gutter: 18pt)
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
      #render-two-col-fazit(fazit-paras, accent: lukb-cyan)
      #if idx < items.len() - 1 [
        #v(12pt)
      ]
    ]
  }

  #if right-items.len() > 0 [
    #render-macro-column(left-items + right-items)
  ] else [
    #render-macro-column(left-items)
  ]

  #v(1fr)
  #block(
    width: 100%,
    fill: lukb-surface,
    stroke: 0.5pt + lukb-border,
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
