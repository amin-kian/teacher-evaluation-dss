/* Renders every `<canvas data-chart>` from the JSON the server put in its
   `data-chart-payload` attribute: a doughnut of the answer distribution, the
   horizontal bars of the per-question averages and the bar per semester of the
   trend. The numbers are never computed here — they come from
   `app/services/scoring.py` through the template, and the colours come from the
   design tokens (`--chart-weak` … `--chart-excellent`), in the fixed
   weak → excellent order. The canvases are re-rendered whenever the live list
   replaces its fragment. */
(() => {
  const BAND_LABELS = {
    weak: "ضعیف",
    average: "متوسط",
    good: "خوب",
    excellent: "عالی",
  };

  function chartTokens() {
    const style = getComputedStyle(document.documentElement);
    const read = (name, fallback) =>
      (style.getPropertyValue(name) || "").trim() || fallback;
    return {
      palette: {
        weak: read("--chart-weak", "#a83d3b"),
        average: read("--chart-average", "#b5822a"),
        good: read("--chart-good", "#2f7f8f"),
        excellent: read("--chart-excellent", "#167a76"),
      },
      accent: read("--color-accent", "#167a76"),
      surface: read("--color-surface", "#ffffff"),
      text: read("--color-text", "#172b32"),
      muted: read("--color-muted", "#52656b"),
      grid: read("--color-border", "#d9e2e4"),
      family: getComputedStyle(document.body).fontFamily,
    };
  }

  function parsePayload(canvas) {
    try {
      return JSON.parse(canvas.dataset.chartPayload || "null");
    } catch (error) {
      return null;
    }
  }

  function valueLabelsPlugin(tokens) {
    return {
      id: "valueLabels",
      afterDatasetsDraw(chart) {
        if (chart.config.type !== "bar") return;
        const dataset = chart.data.datasets[0];
        const meta = chart.getDatasetMeta(0);
        if (!dataset || !meta || !meta.data) return;
        const { ctx, chartArea } = chart;
        const horizontal = chart.options.indexAxis === "y";
        ctx.save();
        ctx.font = `600 12px ${tokens.family}`;
        ctx.textBaseline = "middle";
        meta.data.forEach((element, index) => {
          const value = dataset.data[index];
          const text = typeof value === "number" ? value.toFixed(2) : String(value);
          if (horizontal) {
            const width = ctx.measureText(text).width;
            const inside = element.x - width - 8 < chartArea.left;
            ctx.textAlign = inside ? "left" : "right";
            ctx.fillStyle = inside ? tokens.surface : tokens.text;
            ctx.fillText(text, element.x + (inside ? 6 : -6), element.y);
          } else {
            ctx.textAlign = "center";
            ctx.fillStyle = tokens.text;
            ctx.fillText(text, element.x, element.y - 8);
          }
        });
        ctx.restore();
      },
    };
  }

  function renderDoughnut(canvas, payload, tokens) {
    const counts = payload.counts || [];
    const percents = payload.percents || [];
    return new window.Chart(canvas, {
      type: "doughnut",
      plugins: [valueLabelsPlugin(tokens)],
      data: {
        labels: payload.labels || [],
        datasets: [
          {
            data: counts,
            backgroundColor: (payload.bands || []).map(
              (band) => tokens.palette[band] || tokens.accent
            ),
            borderColor: tokens.surface,
            borderWidth: 2,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "58%",
        plugins: {
          legend: {
            position: "bottom",
            rtl: true,
            labels: {
              usePointStyle: true,
              boxWidth: 10,
              padding: 12,
              generateLabels(chart) {
                const colours = chart.data.datasets[0].backgroundColor;
                return chart.data.labels.map((label, index) => ({
                  text: `${label} — ${counts[index]} (${percents[index]}%)`,
                  fillStyle: colours[index],
                  strokeStyle: colours[index],
                  lineWidth: 0,
                  pointStyle: "circle",
                  hidden: false,
                  index,
                }));
              },
            },
          },
          tooltip: {
            rtl: true,
            callbacks: {
              label: (item) =>
                `${item.label}: ${counts[item.dataIndex]} پاسخ (${percents[item.dataIndex]}%)`,
            },
          },
        },
      },
    });
  }




  function renderQuestionBars(canvas, payload, tokens) {
    const values = payload.values || [];
    const titles = payload.titles || [];
    const bands = payload.bands || [];
    return new window.Chart(canvas, {
      type: "bar",
      plugins: [valueLabelsPlugin(tokens)],
      data: {
        labels: payload.labels || [],
        datasets: [
          {
            data: values,
            backgroundColor: bands.map((band) => tokens.palette[band] || tokens.accent),
            borderRadius: 6,
            borderSkipped: false,
          },
        ],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: {
            min: 0,
            max: 4,
            ticks: { stepSize: 1, color: tokens.muted },
            grid: { color: tokens.grid },
          },
          y: {
            position: "right",
            grid: { display: false },
            ticks: { color: tokens.text },
          },
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            rtl: true,
            callbacks: {
              title: (items) => titles[items[0].dataIndex] || "",
              label: (item) =>
                `میانگین: ${Number(values[item.dataIndex]).toFixed(2)} — ${
                  BAND_LABELS[bands[item.dataIndex]] || ""
                }`,
            },
          },
        },
      },
    });
  }

  function renderRatioBars(canvas, payload, tokens) {
    // Horizontal bars on the fixed 1–4 scale for departments and weakest
    // questions. The full label lives in `titles` (tooltip and text table), so
    // the category axis can stay numeric on a phone.
    const values = payload.values || [];
    const titles = payload.titles || [];
    const bands = payload.bands || [];
    const texts = payload.texts || [];
    return new window.Chart(canvas, {
      type: "bar",
      plugins: [valueLabelsPlugin(tokens)],
      data: {
        labels: payload.labels || [],
        datasets: [
          {
            data: values,
            backgroundColor: bands.map((band) => tokens.palette[band] || tokens.accent),
            borderRadius: 6,
            borderSkipped: false,
          },
        ],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: {
            min: 0,
            max: 4,
            ticks: { stepSize: 1, color: tokens.muted },
            grid: { color: tokens.grid },
          },
          y: {
            position: "right",
            grid: { display: false },
            ticks: { color: tokens.text, maxRotation: 0, autoSkip: false },
          },
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            rtl: true,
            callbacks: {
              title: (items) => titles[items[0].dataIndex] || "",
              label: (item) =>
                texts[item.dataIndex] ||
                `میانگین: ${Number(values[item.dataIndex]).toFixed(2)} — ${
                  BAND_LABELS[bands[item.dataIndex]] || ""
                }`,
            },
          },
        },
      },
    });
  }

  function renderRankingBars(canvas, payload, tokens) {
    // One accent colour, a fixed 1–4 axis and value labels: the category axis
    // carries the rank number, while the full name lives in the tooltip and
    // the table under the chart.
    const values = payload.values || [];
    const titles = payload.titles || [];
    const texts = payload.texts || [];
    return new window.Chart(canvas, {
      type: "bar",
      plugins: [valueLabelsPlugin(tokens)],
      data: {
        labels: payload.labels || [],
        datasets: [
          {
            data: values,
            backgroundColor: tokens.accent,
            borderRadius: 6,
            borderSkipped: false,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: {
            grid: { display: false },
            ticks: { color: tokens.text, maxRotation: 0, autoSkip: false },
          },
          y: {
            position: "right",
            min: 1,
            max: 4,
            ticks: { stepSize: 1, color: tokens.muted },
            grid: { color: tokens.grid },
          },
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            rtl: true,
            callbacks: {
              title: (items) => titles[items[0].dataIndex] || "",
              label: (item) =>
                texts[item.dataIndex] ||
                `امتیاز وزنی: ${Number(values[item.dataIndex]).toFixed(2)}`,
            },
          },
        },
      },
    });
  }

  function renderTrendBars(canvas, payload, tokens) {
    const values = payload.values || [];
    const bands = payload.bands || [];
    const texts = payload.texts || [];
    return new window.Chart(canvas, {
      type: "bar",
      plugins: [valueLabelsPlugin(tokens)],
      data: {
        labels: payload.labels || [],
        datasets: [
          {
            data: values,
            backgroundColor: bands.map((band) => tokens.palette[band] || tokens.accent),
            borderRadius: 6,
            borderSkipped: false,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          x: {
            reverse: true,
            grid: { display: false },
            ticks: { color: tokens.text, maxRotation: 0, autoSkip: false },
          },
          y: {
            position: "right",
            min: 0,
            max: 4,
            ticks: { stepSize: 1, color: tokens.muted },
            grid: { color: tokens.grid },
          },
        },
        plugins: {
          legend: { display: false },
          tooltip: {
            rtl: true,
            callbacks: {
              label: (item) => texts[item.dataIndex] || "",
            },
          },
        },
      },
    });
  }

  function render(canvas) {
    if (canvas.dataset.chartRendered === "true") return;
    if (!window.Chart) return;
    const payload = parsePayload(canvas);
    if (!payload) return;
    const tokens = chartTokens();
    window.Chart.defaults.font.family = tokens.family;
    window.Chart.defaults.font.size = 12;
    window.Chart.defaults.color = tokens.muted;
    window.Chart.defaults.borderColor = tokens.grid;
    const type = canvas.dataset.chart;
    if (type === "doughnut") renderDoughnut(canvas, payload, tokens);
    else if (type === "questions") renderQuestionBars(canvas, payload, tokens);
    else if (type === "departments" || type === "weakest")
      renderRatioBars(canvas, payload, tokens);
    else if (type === "ranking") renderRankingBars(canvas, payload, tokens);
    else if (type === "trend") renderTrendBars(canvas, payload, tokens);
    else return;
    canvas.dataset.chartRendered = "true";
  }

  function renderAll() {
    document.querySelectorAll("canvas[data-chart]").forEach(render);
  }

  let pending = null;
  function scheduleRender() {
    window.clearTimeout(pending);
    pending = window.setTimeout(renderAll, 60);
  }

  renderAll();
  const observer = new MutationObserver(scheduleRender);
  observer.observe(document.body, { childList: true, subtree: true });
})();
