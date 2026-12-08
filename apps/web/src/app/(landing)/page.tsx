import Link from "next/link";
import LandingEffects from "./LandingEffects";

const Arrow = ({ className }: { className?: string }) => (
  <svg className={className} viewBox="0 0 24 24" width="18" height="18" fill="none"
    stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M5 12h14M13 6l6 6-6 6" />
  </svg>
);

const Globe = () => (
  <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor"
    strokeWidth="1.4" strokeLinecap="round" aria-hidden="true">
    <circle cx="12" cy="12" r="9.5" />
    <ellipse cx="12" cy="12" rx="4" ry="9.5" />
    <path d="M2.5 12h19M4 7.2h16M4 16.8h16" />
  </svg>
);

export default function LandingPage() {
  return (
    <div className="landing-page">
      <LandingEffects />
      <a className="skip-link" href="#purpose">Skip to content</a>

      <header className="site-header" id="site-header">
        <div className="container site-header__inner">
          <a className="brand" href="#home" aria-label="Earth Trends, home">
            <span className="brand__mark" aria-hidden="true"><Globe /></span>
            <span className="brand__name">Earth Trends</span>
          </a>
          <nav className="nav" aria-label="Main">
            <a className="nav__link" href="#purpose">Purpose</a>
            <a className="nav__link" href="#data">Data</a>
            <Link className="btn btn--outline" href="/app">Explore project</Link>
          </nav>
        </div>
      </header>

      <main>
        <section className="hero" id="home" data-stage="rain" aria-labelledby="hero-title">
          <div className="hero__bg" aria-hidden="true">
            <canvas className="hero__heat" id="heat" />
            <div className="hero__tint" />
            <div className="hero__grid" />
            <div className="hero__rain-fallback" />
            <canvas className="hero__rain" id="rain" />
            <div className="hero__vignette" />
          </div>

          <div className="container hero__inner">
            <div className="hero__copy">
              <p className="eyebrow">
                <span className="eyebrow__line" aria-hidden="true" />
                Explore the past. Understand the planet.
              </p>
              <h1 className="hero__title" id="hero-title">
                <span className="hero__title-solid">Earth</span>
                <span className="hero__title-outline">Trends.</span>
              </h1>
              <p className="hero__lead">
                Discover how <span className="swap" id="swap">rainfall</span> patterns change across the globe.
                Select a region, explore historical data, and uncover meaningful trends through
                interactive maps and science-backed insights.
              </p>
            </div>

            <aside className="hero__cta" aria-label="Get started">
              <Link className="btn btn--primary" href="/app">
                <span>Explore the Map</span>
                <Arrow />
              </Link>
              <a className="hero__cta-link" href="#data">
                <span>View Data Sources</span>
                <Arrow />
              </a>
            </aside>
          </div>
        </section>

        <section className="section" id="purpose" aria-labelledby="purpose-title">
          <div className="container section__flex">
            <p className="eyebrow eyebrow--dark reveal">
              <span className="eyebrow__line" aria-hidden="true" />
              Purpose
            </p>
            <h2 className="section__title reveal" id="purpose-title">
              Rigorous data to understand a changing planet.
            </h2>
          </div>
        </section>

        <section className="section section--tight" id="data" aria-labelledby="data-title">
          <div className="container">
            <h2 className="sources__title" id="data-title">Our data sources</h2>
            <ul className="cards">
              <li className="card reveal">
                <h3 className="card__title card__title--giovanni"><span>G</span>iovanni</h3>
                <p className="card__text">
                  Geospatial Interactive Online Visualization and Analysis Infrastructure.
                </p>
              </li>
              <li className="card reveal">
                <h3 className="card__title card__title--earthaccess">Google Earth</h3>
                <p className="card__text">
                  Alternative data provider
                </p>
              </li>
            </ul>
          </div>
        </section>
      </main>

      <footer className="site-footer">
        <div className="container site-footer__inner">
          <span>© <span id="year">{new Date().getFullYear()}</span> Earth Trends</span>
          <span>Explore the past. Understand the planet.</span>
          <a className="site-footer__repo" href="https://github.com/FernandoPeraltaCarlos/be-an-earth-system-trend-detective"
            target="_blank" rel="noopener noreferrer">Source on GitHub</a>
        </div>
      </footer>
    </div>
  );
}
