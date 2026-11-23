# Speedometer 3 steps

JIT hints off in both variants. Times are the mean over 5 launches of each launch's mean over 10 Speedometer iterations, ± the 95% confidence interval (t, 4 df). Change is the ratio of means with a Welch 95% confidence interval on log times; negative is faster. TodoMVC-ES5 and TodoMVC-ES6-Webpack-Complex-DOM are TodoMVC-JavaScript-ES5 and TodoMVC-JavaScript-ES6-Webpack-Complex-DOM.

| Workload                            | Step                | Default (ms) | Mono fused stubs (ms) | Change |          95% CI |
|:------------------------------------|:--------------------|-------------:|----------------------:|-------:|----------------:|
| **Charts-chartjs**                  | Draw opaque scatter |   46.7 ± 1.4 |            45.5 ± 0.6 |  -2.5% |   -5.3 to +0.5% |
|                                     | Draw scatter        |   62.7 ± 0.5 |            59.1 ± 0.6 |  -5.8% |   -6.8 to -4.8% |
|                                     | Show tooltip        |   37.2 ± 0.4 |            36.5 ± 0.2 |  -1.7% |   -2.8 to -0.7% |
| **Charts-observable-plot**          | Dotted              |   17.8 ± 0.2 |            17.9 ± 0.1 |  +0.4% |   -0.9 to +1.7% |
|                                     | Stacked by 20       |   41.1 ± 1.9 |            37.8 ± 0.3 |  -8.0% |  -12.1 to -3.8% |
|                                     | Stacked by 6        |   35.1 ± 0.8 |            32.7 ± 0.5 |  -6.8% |   -8.9 to -4.7% |
| **Editor-CodeMirror**               | Highlight           |   25.9 ± 0.4 |            25.9 ± 0.3 |  -0.2% |   -1.7 to +1.4% |
|                                     | Long                |   22.7 ± 0.5 |            21.5 ± 0.2 |  -5.3% |   -7.2 to -3.4% |
| **Editor-TipTap**                   | Highlight           |   45.3 ± 0.3 |            44.3 ± 0.8 |  -2.1% |   -3.8 to -0.4% |
|                                     | Long                |   50.5 ± 0.5 |            51.1 ± 0.3 |  +1.3% |   +0.3 to +2.4% |
| **NewsSite-Next**                   | NavigateToPolitics  |   72.4 ± 0.5 |            70.8 ± 0.6 |  -2.2% |   -3.1 to -1.4% |
|                                     | NavigateToUS        |   77.8 ± 0.5 |            77.5 ± 0.6 |  -0.4% |   -1.3 to +0.5% |
|                                     | NavigateToWorld     |   72.8 ± 0.5 |            72.6 ± 0.6 |  -0.2% |   -1.1 to +0.6% |
| **NewsSite-Nuxt**                   | NavigateToPolitics  |   58.2 ± 1.2 |            57.7 ± 1.4 |  -0.9% |   -3.5 to +1.7% |
|                                     | NavigateToUS        |   65.0 ± 0.6 |            65.2 ± 1.2 |  +0.2% |   -1.7 to +2.1% |
|                                     | NavigateToWorld     |   56.8 ± 0.3 |            56.6 ± 0.3 |  -0.4% |   -1.0 to +0.2% |
| **Perf-Dashboard**                  | Render              |   26.7 ± 1.1 |            26.8 ± 1.7 |  +0.3% |   -5.8 to +6.8% |
|                                     | SelectingPoints     |  121.4 ± 0.8 |           110.9 ± 9.9 |  -8.8% |  -16.2 to -0.7% |
|                                     | SelectingRange      |   66.8 ± 7.1 |            63.8 ± 1.3 |  -4.3% |  -13.5 to +6.0% |
| **React-Stockcharts-SVG**           | PanTheChart         |   21.0 ± 0.8 |            21.3 ± 0.4 |  +1.7% |   -2.2 to +5.6% |
|                                     | Render              |   42.1 ± 0.6 |            41.5 ± 0.7 |  -1.5% |   -3.2 to +0.2% |
|                                     | ZoomTheChart        |   95.2 ± 2.9 |            95.7 ± 2.0 |  +0.6% |   -2.5 to +3.8% |
| **TodoMVC-Angular-Complex-DOM**     | Adding100Items      |   66.5 ± 1.1 |            66.8 ± 1.0 |  +0.5% |   -1.4 to +2.3% |
|                                     | CompletingAllItems  |   25.4 ± 0.4 |            23.4 ± 0.4 |  -8.0% |   -9.6 to -6.3% |
|                                     | DeletingAllItems    |   22.9 ± 1.0 |            21.6 ± 0.5 |  -5.6% |   -9.5 to -1.5% |
| **TodoMVC-Backbone**                | Adding100Items      |   38.9 ± 0.5 |            39.4 ± 0.5 |  +1.3% |   -0.2 to +2.7% |
|                                     | CompletingAllItems  |   19.6 ± 0.7 |            19.4 ± 0.2 |  -1.1% |   -4.4 to +2.3% |
|                                     | DeletingAllItems    |   14.4 ± 0.1 |            14.5 ± 0.6 |  +0.8% |   -3.4 to +5.1% |
| **TodoMVC-ES5**                     | Adding100Items      |   53.9 ± 1.0 |            53.3 ± 0.6 |  -1.2% |   -2.9 to +0.6% |
|                                     | CompletingAllItems  |   17.3 ± 0.9 |            16.8 ± 0.8 |  -2.7% |   -8.1 to +3.1% |
|                                     | DeletingAllItems    |   12.8 ± 0.2 |            12.5 ± 0.0 |  -2.5% |   -4.1 to -1.0% |
| **TodoMVC-ES6-Webpack-Complex-DOM** | Adding100Items      |   48.0 ± 1.3 |            47.3 ± 0.8 |  -1.5% |   -4.1 to +1.2% |
|                                     | CompletingAllItems  |   20.3 ± 0.3 |            20.3 ± 0.3 |  -0.0% |   -1.8 to +1.8% |
|                                     | DeletingAllItems    |   13.9 ± 0.2 |            13.8 ± 0.2 |  -0.7% |   -2.7 to +1.3% |
| **TodoMVC-Lit-Complex-DOM**         | Adding100Items      |   17.3 ± 0.4 |            17.9 ± 0.7 |  +3.6% |   -0.3 to +7.6% |
|                                     | CompletingAllItems  |   10.0 ± 0.3 |            10.2 ± 0.3 |  +1.4% |   -2.0 to +4.8% |
|                                     | DeletingAllItems    |    7.2 ± 0.1 |             7.1 ± 0.1 |  -0.8% |   -2.5 to +0.9% |
| **TodoMVC-Preact-Complex-DOM**      | Adding100Items      |   12.1 ± 0.2 |            12.4 ± 0.2 |  +2.7% |   +0.9 to +4.6% |
|                                     | CompletingAllItems  |    9.3 ± 0.3 |             9.7 ± 0.3 |  +4.1% |   +0.2 to +8.1% |
|                                     | DeletingAllItems    |    5.7 ± 0.1 |             5.7 ± 0.1 |  -0.6% |   -2.5 to +1.4% |
| **TodoMVC-React-Complex-DOM**       | Adding100Items      |   48.3 ± 0.9 |            49.0 ± 0.3 |  +1.5% |   -0.4 to +3.4% |
|                                     | CompletingAllItems  |   36.4 ± 0.2 |            35.1 ± 0.4 |  -3.6% |   -4.7 to -2.5% |
|                                     | DeletingAllItems    |   26.5 ± 0.4 |            25.1 ± 0.2 |  -5.4% |   -6.6 to -4.1% |
| **TodoMVC-React-Redux**             | Adding100Items      |   51.2 ± 0.8 |            52.8 ± 0.2 |  +3.0% |   +1.5 to +4.6% |
|                                     | CompletingAllItems  |   43.7 ± 0.4 |            42.2 ± 0.3 |  -3.5% |   -4.4 to -2.5% |
|                                     | DeletingAllItems    |   29.3 ± 0.3 |            28.0 ± 0.3 |  -4.5% |   -5.7 to -3.3% |
| **TodoMVC-Svelte-Complex-DOM**      | Adding100Items      |   12.0 ± 0.2 |            12.5 ± 0.2 |  +4.7% |   +2.5 to +7.0% |
|                                     | CompletingAllItems  |    7.3 ± 0.2 |             7.4 ± 0.3 |  +0.7% |   -3.3 to +4.9% |
|                                     | DeletingAllItems    |    5.9 ± 0.0 |             5.9 ± 0.1 |  +1.0% |   -0.7 to +2.7% |
| **TodoMVC-Vue**                     | Adding100Items      |   28.0 ± 0.7 |            29.2 ± 0.8 |  +4.3% |   +1.2 to +7.6% |
|                                     | CompletingAllItems  |   10.5 ± 0.3 |            11.0 ± 0.2 |  +5.1% |   +1.8 to +8.6% |
|                                     | DeletingAllItems    |   11.0 ± 0.3 |            11.1 ± 0.1 |  +1.7% |   -1.0 to +4.4% |
| **TodoMVC-WebComponents**           | Adding100Items      |   20.2 ± 0.2 |            20.6 ± 0.3 |  +1.7% |   +0.2 to +3.4% |
|                                     | CompletingAllItems  |    7.6 ± 0.2 |             7.6 ± 0.1 |  -0.3% |   -2.5 to +1.9% |
|                                     | DeletingAllItems    |    8.2 ± 0.2 |             8.1 ± 0.1 |  -0.5% |   -3.0 to +2.1% |
| **TodoMVC-jQuery**                  | Adding100Items      |   80.5 ± 2.0 |            81.5 ± 1.4 |  +1.2% |   -1.4 to +3.9% |
|                                     | CompletingAllItems  |  141.7 ± 2.4 |           142.2 ± 4.9 |  +0.4% |   -3.0 to +3.8% |
|                                     | DeletingAllItems    |   93.3 ± 4.0 |           92.9 ± 12.3 |  -0.7% | -12.2 to +12.3% |

## Geomean of step times

| Variant          | Launch 1 | Launch 2 | Launch 3 | Launch 4 | Launch 5 |    Mean (ms) | Change |        95% CI |
|:-----------------|---------:|---------:|---------:|---------:|---------:|-------------:|-------:|--------------:|
| Default          |    28.45 |    28.63 |    28.26 |    28.55 |    28.41 | 28.46 ± 0.18 |        |               |
| Mono fused stubs |    28.18 |    28.22 |    28.10 |    28.30 |    28.20 | 28.20 ± 0.09 |  -0.9% | -1.5 to -0.3% |
