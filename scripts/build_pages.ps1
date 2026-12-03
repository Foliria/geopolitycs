$root = "C:\Users\danie\.gemini\antigravity\scratch\web-geopolitica"
$articles = Get-Content "$root\data\articles.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$siteUrl = "https://tu-usuario.github.io/tu-repo"
$today = (Get-Date).ToUniversalTime().ToString("yyyy-MM-dd")
$todayLabel = (Get-Date).ToUniversalTime().ToString("dd MMM yyyy").ToUpper()

$regions = @{
  "norteamerica"   = @{ label = "Norteamérica"; title = "Norteamérica — Estrategia, Comercio, Tecnología y Defensa"; desc = "Análisis geopolítico de Estados Unidos y Canadá: política comercial, IA, energía, seguridad hemisférica y el Ártico." }
  "indo-pacifico"  = @{ label = "Indo-Pacífico"; title = "Indo-Pacífico — Geopolítica, Semiconductores y Rutas Marítimas"; desc = "Análisis sobre el Estrecho de Malaca, China, Taiwán, Japón, India, ASEAN y cadenas tecnológicas en el Indo-Pacífico." }
  "europa-eurasia" = @{ label = "Europa y Eurasia"; title = "Europa y Eurasia — Seguridad, Energía y Corredores Continentales"; desc = "Cobertura estratégica sobre la Unión Europea, OTAN, Ucrania, el Cáucaso, Asia Central y el Ártico." }
  "america-latina" = @{ label = "América Latina"; title = "América Latina — Minerales Críticos, Comercio y Diplomacia"; desc = "Análisis geopolítico de América Latina: litio, Canal de Panamá, integración regional y relaciones con grandes potencias." }
  "oriente-medio"  = @{ label = "Oriente Medio"; title = "Oriente Medio — Energía, Mar Rojo y Equilibrio Regional"; desc = "Seguimiento estratégico del Golfo Pérsico, Estrecho de Ormuz, Mar Rojo, Bab el-Mandeb y diplomacia regional." }
}

function Esc($s) { [System.Net.WebUtility]::HtmlEncode($s) }

function Get-Head($title, $desc, $rel, $canon, $ogType, $jsonLd) {
  $ld = if ($jsonLd) { "`n  <script type=`"application/ld+json`">`n$jsonLd`n  </script>" } else { "" }
  return @"
<!DOCTYPE html>
<html lang="es" data-theme="light">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>$(Esc $title)</title>
  <meta name="description" content="$(Esc $desc)" />
  <link rel="canonical" href="$siteUrl/$canon" />
  <meta property="og:type" content="$ogType" />
  <meta property="og:title" content="$(Esc $title)" />
  <meta property="og:description" content="$(Esc $desc)" />
  <meta property="og:site_name" content="EJE GLOBAL" />
  <meta name="twitter:card" content="summary" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;600&family=Newsreader:ital,opsz,wght@0,6..72,400;0,6..72,600;0,6..72,700;1,6..72,400&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="${rel}styles.css" />$ld
</head>
"@
}

function Get-Header($rel, $active) {
  $items = @(
    @("inicio", "${rel}index.html", "Portada"),
    @("norteamerica", "${rel}regiones/norteamerica.html", "Norteamérica"),
    @("indo-pacifico", "${rel}regiones/indo-pacifico.html", "Indo-Pacífico"),
    @("europa-eurasia", "${rel}regiones/europa-eurasia.html", "Europa y Eurasia"),
    @("america-latina", "${rel}regiones/america-latina.html", "América Latina"),
    @("oriente-medio", "${rel}regiones/oriente-medio.html", "Oriente Medio"),
    @("puntos-criticos", "${rel}puntos-criticos.html", "Puntos Críticos"),
    @("dossiers", "${rel}dossiers.html", "Dossiers")
  )
  $links = ($items | ForEach-Object {
    $cls = if ($_[0] -eq $active) { "active" } else { "" }
    "        <a href=`"$($_[1])`" class=`"$cls`">$($_[2])</a>"
  }) -join "`n"

  return @"
<body>
  <div class="utility-bar">
    <div class="container utility-inner">
      <div class="ticker-wrap">
        <span class="ticker-badge">RADAR GLOBAL</span>
        <p class="ticker-text">Cobertura estratégica multipágina · Actualización diaria automatizada</p>
      </div>
      <span class="utility-meta">$todayLabel</span>
    </div>
  </div>
  <header class="site-header">
    <div class="container">
      <div class="masthead">
        <a href="${rel}index.html" class="brand">
          <span class="brand-title">EJE GLOBAL</span>
          <span class="brand-sub">Observatorio de Geopolítica y Estrategia</span>
        </a>
        <div class="header-controls">
          <button class="theme-btn" id="theme-toggle" type="button" aria-label="Cambiar tema claro u oscuro">☾ Modo Oscuro</button>
          <button class="menu-toggle" id="menu-toggle" type="button" aria-label="Abrir menú" aria-expanded="false">
            <span></span><span></span><span></span>
          </button>
        </div>
      </div>
      <nav class="nav-bar" id="main-nav" aria-label="Secciones principales">
$links
      </nav>
    </div>
  </header>
"@
}

function Get-Footer($rel) {
  return @"
  <footer class="site-footer">
    <div class="container footer-grid">
      <div>
        <strong>EJE GLOBAL</strong>
        <p>Publicación independiente de análisis geopolítico. HTML puro, SEO multipágina y despliegue gratuito en GitHub Pages.</p>
      </div>
      <div class="footer-links">
        <a href="${rel}index.html">Portada</a>
        <a href="${rel}puntos-criticos.html">Puntos Críticos</a>
        <a href="${rel}dossiers.html">Dossiers</a>
        <a href="${rel}sitemap.xml">Sitemap SEO</a>
      </div>
    </div>
  </footer>
  <script src="${rel}app.js"></script>
</body>
</html>
"@
}

function Get-Card($a, $rel) {
  $href = "${rel}articulos/$($a.slug).html"
  return @"
        <article class="editorial-card">
          <div>
            <div class="meta-line">
              <span class="kicker">$(Esc $a.region_label)</span>
              <span>$(Esc $a.date) · $(Esc $a.read_time)</span>
            </div>
            <h3><a href="$href">$(Esc $a.title)</a></h3>
            <p>$(Esc $a.excerpt)</p>
          </div>
          <a class="card-read" href="$href">Leer artículo completo →</a>
        </article>
"@
}

New-Item -ItemType Directory -Force -Path "$root\regiones", "$root\articulos" | Out-Null

$lead = $articles[0]
$briefs = ($articles[1..4] | ForEach-Object {
  @"
          <article class="brief-item">
            <span class="kicker">$(Esc $_.region_label)</span>
            <h3><a href="articulos/$($_.slug).html">$(Esc $_.title)</a></h3>
            <p>$(Esc $_.date) · $(Esc $_.source_name)</p>
          </article>
"@
}) -join "`n"
$cards = ($articles[1..6] | ForEach-Object { Get-Card $_ "" }) -join "`n"
$ldHome = @{ "@context" = "https://schema.org"; "@type" = "WebSite"; "name" = "EJE GLOBAL"; "url" = "$siteUrl/index.html" } | ConvertTo-Json -Compress
$indexHtml = (Get-Head "EJE GLOBAL — Análisis Geopolítico y Estrategia Internacional" "Portal editorial de geopolítica con cobertura diaria por regiones, corredores marítimos y dossiers estratégicos." "" "index.html" "website" $ldHome) + "`n" + (Get-Header "" "inicio") + @"
  <main>
    <section class="lead-section">
      <div class="container lead-grid">
        <article class="lead-story">
          <div class="meta-line">
            <span class="kicker">PORTADA · $(Esc $lead.region_label)</span>
            <span>$(Esc $lead.date) · $(Esc $lead.read_time) lectura</span>
          </div>
          <h1><a href="articulos/$($lead.slug).html">$(Esc $lead.title)</a></h1>
          <p class="lead-excerpt">$(Esc $lead.excerpt)</p>
          <a class="btn btn-primary" href="articulos/$($lead.slug).html">Leer análisis principal →</a>
          <a class="btn btn-outline" href="puntos-criticos.html">Explorar puntos críticos</a>
        </article>
        <aside class="sidebar-briefs" aria-label="Últimos despachos">
          <h2>Últimos despachos</h2>
$briefs
        </aside>
      </div>
    </section>
    <section class="section">
      <div class="container">
        <div class="section-head">
          <h2>Cobertura reciente</h2>
          <a class="section-link" href="regiones/indo-pacifico.html">Explorar por regiones →</a>
        </div>
        <div class="articles-grid">
$cards
        </div>
      </div>
    </section>
    <section class="section section-alt">
      <div class="container newsletter-box">
        <div>
          <span class="kicker">EDICIÓN AUTOMATIZADA</span>
          <h2>Actualización diaria en GitHub Pages</h2>
          <p>Cada artículo y cada sección regional cuenta con su propia URL indexable, metadatos OpenGraph y datos estructurados Schema.org.</p>
        </div>
        <form class="newsletter-form" id="newsletter-form">
          <label for="email-input" class="sr-only">Correo electrónico</label>
          <input type="email" id="email-input" placeholder="tu@correo.com" required />
          <button type="submit" class="btn btn-primary">Suscribirse</button>
          <p class="form-feedback" id="form-feedback" aria-live="polite"></p>
        </form>
      </div>
    </section>
  </main>
"@ + (Get-Footer "")
[System.IO.File]::WriteAllText("$root\index.html", $indexHtml, [System.Text.UTF8Encoding]::new($false))

foreach ($key in $regions.Keys) {
  $info = $regions[$key]
  $regArts = $articles | Where-Object { $_.region -eq $key }
  $regCards = ($regArts | ForEach-Object { Get-Card $_ "../" }) -join "`n"
  $ldReg = @{ "@context" = "https://schema.org"; "@type" = "CollectionPage"; "name" = $info.title; "url" = "$siteUrl/regiones/$key.html" } | ConvertTo-Json -Compress
  $regHtml = (Get-Head "$($info.title) | EJE GLOBAL" $info.desc "../" "regiones/$key.html" "website" $ldReg) + "`n" + (Get-Header "../" $key) + @"
  <main class="section">
    <div class="container">
      <div class="breadcrumbs"><a href="../index.html">Portada</a> / <span>$(Esc $info.label)</span></div>
      <div class="section-head">
        <div>
          <span class="kicker">SECCIÓN REGIONAL</span>
          <h1>$(Esc $info.label)</h1>
          <p>$(Esc $info.desc)</p>
        </div>
      </div>
      <div class="articles-grid">
$regCards
      </div>
    </div>
  </main>
"@ + (Get-Footer "../")
  [System.IO.File]::WriteAllText("$root\regiones\$key.html", $regHtml, [System.Text.UTF8Encoding]::new($false))
}

foreach ($a in $articles) {
  $paras = ($a.body | ForEach-Object { "          <p>$(Esc $_)</p>" }) -join "`n"
  $sourceBox = ""
  if ($a.sources -and $a.sources.Count -gt 0) {
    $srcItems = ($a.sources | ForEach-Object {
      if ($_.url) { "<li><a href=`"$(Esc $_.url)`" target=`"_blank`" rel=`"noopener noreferrer`">$(Esc $_.name)</a></li>" }
      else { "<li>$(Esc $_.name)</li>" }
    }) -join "`n            "
    $sourceBox = @"
          <aside class="source-box" aria-label="Fuentes y agencias consultadas">
            <strong>Fuentes y agencias de referencia:</strong>
            <ul>
            $srcItems
            </ul>
          </aside>
"@
  } elseif ($a.source_name) {
    $srcLink = if ($a.source_url) { " — <a href=`"$(Esc $a.source_url)`" target=`"_blank`" rel=`"noopener noreferrer`">Consultar despacho original</a>" } else { "" }
    $sourceBox = @"
          <aside class="source-box" aria-label="Fuentes y agencias consultadas">
            <strong>Fuentes y agencias de referencia:</strong> $(Esc $a.source_name)$srcLink
          </aside>
"@
  }
  $related = ($articles | Where-Object { $_.slug -ne $a.slug } | Select-Object -First 3 | ForEach-Object {
    @"
          <article class="brief-item">
            <span class="kicker">$(Esc $_.region_label)</span>
            <h3><a href="$($_.slug).html">$(Esc $_.title)</a></h3>
            <p>$(Esc $_.date)</p>
          </article>
"@
  }) -join "`n"
  $ldArt = @{ "@context" = "https://schema.org"; "@type" = "NewsArticle"; "headline" = $a.title; "datePublished" = $a.date; "mainEntityOfPage" = "$siteUrl/articulos/$($a.slug).html" } | ConvertTo-Json -Compress
  $artHtml = (Get-Head "$($a.title) | EJE GLOBAL" $a.excerpt "../" "articulos/$($a.slug).html" "article" $ldArt) + "`n" + (Get-Header "../" $a.region) + @"
  <main class="container">
    <nav class="breadcrumbs" aria-label="Ruta de navegación">
      <a href="../index.html">Portada</a> / <a href="../regiones/$($a.region).html">$(Esc $a.region_label)</a> / <span>Artículo</span>
    </nav>
    <div class="article-layout">
      <article>
        <header class="article-header">
          <div class="meta-line">
            <span class="kicker">$(Esc $a.region_label)</span>
            <span>$(Esc $a.date) · $(Esc $a.read_time)</span>
          </div>
          <h1>$(Esc $a.title)</h1>
          <p class="article-deck">$(Esc $a.excerpt)</p>
        </header>
        <div class="article-prose">
$paras
$sourceBox
        </div>
      </article>
      <aside class="sidebar-briefs" aria-label="Lecturas relacionadas">
        <h2>Lecturas relacionadas</h2>
$related
      </aside>
    </div>
  </main>
"@ + (Get-Footer "../")
  [System.IO.File]::WriteAllText("$root\articulos\$($a.slug).html", $artHtml, [System.Text.UTF8Encoding]::new($false))
}

$chokeHtml = (Get-Head "Puntos Críticos del Comercio y la Energía | EJE GLOBAL" "Análisis interactivo de los principales estrechos y canales marítimos: Malaca, Ormuz, Suez y Panamá." "" "puntos-criticos.html" "website" $null) + "`n" + (Get-Header "" "puntos-criticos") + @"
  <main class="section">
    <div class="container">
      <div class="breadcrumbs"><a href="index.html">Portada</a> / <span>Puntos Críticos</span></div>
      <div class="section-head">
        <div>
          <span class="kicker">GEOGRAFÍA DEL PODER</span>
          <h1>Puntos críticos del comercio y la energía</h1>
          <p>Selecciona un nodo estratégico para consultar su volumen de tránsito, riesgos geopolíticos y actores involucrados.</p>
        </div>
      </div>
      <div class="chokepoints-grid">
        <div class="choke-list">
          <button class="choke-btn active" type="button" data-choke="malaca"><span class="kicker">01 · ASIA</span><strong>Estrecho de Malaca</strong><small>Conector entre el Índico y el Pacífico</small></button>
          <button class="choke-btn" type="button" data-choke="ormuz"><span class="kicker">02 · GOLFO PÉRSICO</span><strong>Estrecho de Ormuz</strong><small>Arteria energética de hidrocarburos</small></button>
          <button class="choke-btn" type="button" data-choke="suez"><span class="kicker">03 · MAR ROJO</span><strong>Canal de Suez y Bab el-Mandeb</strong><small>Ruta directa Europa - Asia</small></button>
          <button class="choke-btn" type="button" data-choke="panama"><span class="kicker">04 · AMÉRICA</span><strong>Canal de Panamá</strong><small>Puente interoceánico</small></button>
        </div>
        <div class="choke-panel" id="choke-panel" aria-live="polite"></div>
      </div>
    </div>
  </main>
"@ + (Get-Footer "")
[System.IO.File]::WriteAllText("$root\puntos-criticos.html", $chokeHtml, [System.Text.UTF8Encoding]::new($false))

$dossCards = ($articles | Where-Object { $_.is_dossier } | ForEach-Object { Get-Card $_ "" }) -join "`n"
$dossHtml = (Get-Head "Dossiers Estratégicos | EJE GLOBAL" "Informes temáticos en profundidad sobre minerales críticos, cables submarinos y rutas del Ártico." "" "dossiers.html" "website" $null) + "`n" + (Get-Header "" "dossiers") + @"
  <main class="section">
    <div class="container">
      <div class="breadcrumbs"><a href="index.html">Portada</a> / <span>Dossiers</span></div>
      <div class="section-head">
        <div>
          <span class="kicker">SERIES ESPECIALES</span>
          <h1>Dossiers de lectura profunda</h1>
          <p>Investigaciones temáticas de largo plazo sobre recursos, infraestructura digital y cambios geográficos.</p>
        </div>
      </div>
      <div class="articles-grid">
$dossCards
      </div>
    </div>
  </main>
"@ + (Get-Footer "")
[System.IO.File]::WriteAllText("$root\dossiers.html", $dossHtml, [System.Text.UTF8Encoding]::new($false))

$urls = @("index.html", "puntos-criticos.html", "dossiers.html") + ($regions.Keys | ForEach-Object { "regiones/$_.html" }) + ($articles | ForEach-Object { "articulos/$($_.slug).html" })
$urlNodes = ($urls | ForEach-Object { "  <url><loc>$siteUrl/$_</loc><lastmod>$today</lastmod></url>" }) -join "`n"
$sitemap = "<?xml version=`"1.0`" encoding=`"UTF-8`"?>`n<urlset xmlns=`"http://www.sitemaps.org/schemas/sitemap/0.9`">`n$urlNodes`n</urlset>`n"
[System.IO.File]::WriteAllText("$root\sitemap.xml", $sitemap, [System.Text.UTF8Encoding]::new($false))

Write-Output "Generated $($articles.Count) articles, $($regions.Count) regions, index, puntos-criticos, dossiers, and sitemap.xml."
