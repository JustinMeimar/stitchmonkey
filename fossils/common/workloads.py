"""The workload (sub-benchmark) each benchmark's scripts belong to, by their
filename, or None for scripts that belong to no single workload."""

# Speedometer 3's default workloads, by a part of the path of their scripts.
# Charts and editors share a directory, so their pages and bundles are named.
SPEEDOMETER3 = [
    ('/todomvc/vanilla-examples/javascript-es5/', 'TodoMVC-JavaScript-ES5'),
    ('/todomvc/vanilla-examples/javascript-es6-webpack-complex/',
     'TodoMVC-JavaScript-ES6-Webpack-Complex-DOM'),
    ('/todomvc/vanilla-examples/javascript-web-components/', 'TodoMVC-WebComponents'),
    ('/todomvc/architecture-examples/react-complex/', 'TodoMVC-React-Complex-DOM'),
    ('/todomvc/architecture-examples/react-redux/', 'TodoMVC-React-Redux'),
    ('/todomvc/architecture-examples/backbone/', 'TodoMVC-Backbone'),
    ('/todomvc/architecture-examples/angular-complex/', 'TodoMVC-Angular-Complex-DOM'),
    ('/todomvc/architecture-examples/vue/', 'TodoMVC-Vue'),
    ('/todomvc/architecture-examples/jquery/', 'TodoMVC-jQuery'),
    ('/todomvc/architecture-examples/preact-complex/', 'TodoMVC-Preact-Complex-DOM'),
    ('/todomvc/architecture-examples/svelte-complex/', 'TodoMVC-Svelte-Complex-DOM'),
    ('/todomvc/architecture-examples/lit-complex/', 'TodoMVC-Lit-Complex-DOM'),
    ('/newssite/news-next/', 'NewsSite-Next'),
    ('/newssite/news-nuxt/', 'NewsSite-Nuxt'),
    ('/editors/dist/codemirror.html', 'Editor-CodeMirror'),
    ('/editors/dist/assets/codemirror-', 'Editor-CodeMirror'),
    ('/editors/dist/tiptap.html', 'Editor-TipTap'),
    ('/editors/dist/assets/tiptap-', 'Editor-TipTap'),
    ('/charts/dist/observable-plot.html', 'Charts-observable-plot'),
    ('/charts/dist/assets/plot-', 'Charts-observable-plot'),
    ('/charts/dist/chartjs.html', 'Charts-chartjs'),
    ('/charts/dist/assets/chartjs-', 'Charts-chartjs'),
    ('/react-stockcharts/', 'React-Stockcharts-SVG'),
    ('/perf.webkit.org/', 'Perf-Dashboard'),
]


def speedometer3(filename):
    for part, name in SPEEDOMETER3:
        if part in filename:
            return name
    return None


# Octane's benchmarks, by the start of the name of their scripts. Each runs in
# its own shell process; base.js and the run-*.js drivers belong to none.
OCTANE = ['richards', 'deltablue', 'crypto', 'raytrace', 'earley-boyer', 'regexp',
          'splay', 'navier-stokes', 'pdfjs', 'mandreel', 'gbemu', 'code-load', 'box2d',
          'zlib', 'typescript']


def octane(filename):
    name = filename.rsplit('/', 1)[-1]
    for benchmark in OCTANE:
        if name.startswith(benchmark):
            return benchmark
    return None
