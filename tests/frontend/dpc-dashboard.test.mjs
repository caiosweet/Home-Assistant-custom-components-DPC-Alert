// Tests of the DPC Alert dashboard strategy: node --test tests/frontend
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  ALERT_COLORS,
  CRITICALITY_COLORS,
  HIGHEST_ALERT_COLORS,
  NEARBY_PHENOMENA_COLORS,
  PRECIPITATION_COLORS,
  colorByState,
  dashboardSuggestion,
  dayName,
  entityName,
  findPlaces,
  generateDashboard,
  generateView,
  isAtLeast,
  lastDayBelowPlace,
  shownWithData,
  slugify,
  textsIn,
  translated,
  withTexts,
} from "../../custom_components/dpc/frontend/dpc-dashboard.js";
import { homeAssistant, placeDevices, placeEntities } from "./fixtures.mjs";

/** The texts of the integration in Portuguese, some of them. */
const PORTUGUESE = {
  "component.dpc.entity.sensor.precipitation.name": "Precipitação",
  "component.dpc.entity.image.criticality_map.name": "Mapa de criticidade",
  "component.dpc.entity.binary_sensor.hydraulic_risk.name": "Risco hidráulico",
  "component.dpc.device.today.name": "{place} · Hoje",
};

/**
 * Return a Home Assistant whose frontend loads the texts of the integration
 * in Portuguese: the entities first, then the devices.
 */
function portuguese(hass) {
  const loaded = [];
  const localize = (key, values = {}) =>
    loaded.includes("device") || !key.includes(".device.")
      ? (PORTUGUESE[key] ?? "").replace(/\{(\w+)\}/g, (_, name) => values[name])
      : "";
  return {
    ...hass,
    loadBackendTranslation: async (category, integration) => {
      assert.equal(integration, "dpc");
      loaded.push(category);
      return localize;
    },
  };
}

/** Return the cards of the grids two by two, in their stack; any other card itself. */
const inGrid = (card) => {
  if (card.type === "vertical-stack" && card.cards[0]?.type === "grid") {
    return card.cards.flatMap((grid) => grid.cards);
  }
  return [card];
};

/** Return the cards of the sections of a view in one column, those two by two too. */
const cardsOf = (view) =>
  inOneColumn(view)
    .flatMap((section) => section.cards)
    .flatMap(inGrid);

/** Return the cards of an entity in a view. */
const cardsFor = (view, entity) => cardsOf(view).filter((card) => card.entity === entity);

/**
 * Return the sections of a view in one column of the view each: without the
 * section of today across two columns, shown on a wide screen only.
 */
const inOneColumn = (view) => view.sections.filter((section) => !section.column_span);

/** Return the color of each state of the cards of an entity colored by state. */
function colorsOf(view, entity) {
  return Object.fromEntries(
    cardsFor(view, entity)
      .filter((card) => card.visibility[0].state !== undefined)
      .map((card) => [card.visibility[0].state, card.color]),
  );
}

describe("dashboard", () => {
  it("has a view per place, sorted by name, its tab named after it", () => {
    assert.deepEqual(generateDashboard(homeAssistant()).views, [
      {
        title: "Milano",
        path: "milano",
        strategy: { type: "custom:dpc-alert", device_id: "milano" },
      },
      {
        title: "Roma",
        path: "roma",
        strategy: { type: "custom:dpc-alert", device_id: "roma" },
      },
    ]);
  });

  it("gives places of the same name different paths", () => {
    const hass = homeAssistant({ entities: placeEntities("peglio2", "dpc_peglio_2") });
    hass.devices.milano.name_by_user = "Peglio";
    Object.assign(hass.devices, placeDevices("peglio2", "Peglio"));

    const paths = generateDashboard(hass).views.map((view) => view.path);

    assert.deepEqual(paths, ["peglio", "peglio-2", "roma"]);
  });

  it("asks for a place when there is none", () => {
    const hass = { ...homeAssistant(), entities: {}, locale: { language: "it" } };

    const [view] = generateDashboard(hass).views;

    assert.match(view.cards[0].content, /Aggiungi un luogo/);
  });

  it("ignores hidden entities and entities without device", () => {
    const hass = homeAssistant({
      entities: [
        { entity_id: "sensor.hidden", platform: "dpc", device_id: "hidden", hidden: true },
        { entity_id: "sensor.loose", platform: "dpc", device_id: null },
      ],
    });

    assert.deepEqual(
      findPlaces(hass).map((place) => place.name),
      ["Milano", "Roma"],
    );
  });

  it("finds the entities of a place on the devices of its days", () => {
    const [, roma] = findPlaces(homeAssistant());

    assert.equal(roma.entity("sensor", "highest_alert"), "sensor.dpc_roma_highest_alert");
    assert.equal(roma.entity("sensor", "alert", "tomorrow"), "sensor.dpc_roma_tomorrow_alert");
    assert.equal(roma.entity("sensor", "alert"), undefined);
    assert.equal(
      roma.entity("sensor", "precipitation", "aftertomorrow"),
      "sensor.dpc_roma_after_tomorrow_precipitation",
    );
  });

  it("leaves out a day whose place is gone", () => {
    const hass = homeAssistant();
    delete hass.devices.milano;

    assert.deepEqual(
      findPlaces(hass).map((place) => place.name),
      ["Roma"],
    );
  });
});

describe("view of a place", () => {
  it("has a section for the place and one for each of its days", () => {
    const view = generateView({ device_id: "roma" }, homeAssistant());

    assert.equal(view.type, "sections");
    // The days as their devices name them, without the place
    assert.deepEqual(
      inOneColumn(view).map((section) => section.cards[0].heading),
      ["Roma", "Today", "Tomorrow", "Day after tomorrow"],
    );
  });

  it("shows only the days the place has", () => {
    const hass = homeAssistant();
    for (const [id, entry] of Object.entries(hass.entities)) {
      if (entry.device_id === "roma-tomorrow") delete hass.entities[id];
    }

    const view = generateView({ device_id: "roma" }, hass);

    assert.deepEqual(
      inOneColumn(view).map((section) => section.cards[0].heading),
      ["Roma", "Today", "Day after tomorrow"],
    );
  });

  it("names a day as the user named its device", () => {
    const hass = homeAssistant();
    hass.devices["roma-today"].name_by_user = "Oggi a casa";

    const view = generateView({ device_id: "roma" }, hass);

    assert.equal(inOneColumn(view)[1].cards[0].heading, "Oggi a casa");
  });

  it("shows the highest alert and precipitation of the place in the colors of DPC", () => {
    const view = generateView({ device_id: "roma" }, homeAssistant());

    assert.deepEqual(colorsOf(view, "sensor.dpc_roma_highest_alert"), {
      1: "#90c985",
      2: "#f8f865",
      3: "#f0bf01",
      4: "#fd6767",
    });
    assert.deepEqual(colorsOf(view, "sensor.dpc_roma_highest_precipitation"), {
      // In the scale of the alerts: none green, as no alert, rather than
      // white; heavy and very heavy both red
      1: "#90c985",
      2: "#f8f865",
      3: "#f0bf01",
      4: "#fd6767",
      5: "#fd6767",
    });
  });

  it("shows the alert of each day in the color of its level", () => {
    const view = generateView({ device_id: "roma" }, homeAssistant());
    const today = cardsFor(view, "sensor.dpc_roma_today_alert");

    assert.deepEqual(
      today.map((card) => [card.color, card.visibility]),
      [
        [
          "#90c985",
          [{ condition: "state", entity: "sensor.dpc_roma_today_alert", state: "green" }],
        ],
        [
          "#f8f865",
          [{ condition: "state", entity: "sensor.dpc_roma_today_alert", state: "yellow" }],
        ],
        [
          "#f0bf01",
          [{ condition: "state", entity: "sensor.dpc_roma_today_alert", state: "orange" }],
        ],
        ["#fd6767", [{ condition: "state", entity: "sensor.dpc_roma_today_alert", state: "red" }]],
        [
          undefined,
          [
            {
              condition: "state",
              entity: "sensor.dpc_roma_today_alert",
              state_not: ["green", "yellow", "orange", "red", "unknown", "unavailable"],
            },
          ],
        ],
      ],
    );
    assert.deepEqual(today[0].state_content, ["state", "risks"]);
    assert.deepEqual(today[0].name, { type: "entity" });
  });

  it("colors the criticality and the level of each risk by their level", () => {
    const view = generateView({ device_id: "roma" }, homeAssistant());

    const criticality = colorsOf(view, "sensor.dpc_roma_today_criticality");
    assert.equal(Object.keys(criticality).length, 10);
    assert.equal(criticality.absent, "#90c985");
    assert.equal(criticality.ordinary_thunderstorms, "#f8f865");
    assert.equal(criticality.moderate_hydrogeological, "#f0bf01");
    assert.equal(criticality.high_hydraulic, "#fd6767");
    assert.deepEqual(colorsOf(view, "sensor.dpc_roma_tomorrow_hydraulic_risk_level"), ALERT_COLORS);
  });

  it("shows a banner per risk on, in the color of its level", () => {
    const view = generateView({ device_id: "roma" }, homeAssistant());
    const banners = cardsFor(view, "binary_sensor.dpc_roma_tomorrow_hydrogeological_risk");

    // Visible in the state of the level of the same risk and day
    assert.deepEqual(
      banners.map((card) => [card.type, card.alert_color, card.visibility[1]]),
      Object.entries(ALERT_COLORS).map(([level, color]) => [
        "alert",
        color,
        {
          condition: "state",
          entity: "sensor.dpc_roma_tomorrow_hydrogeological_risk_level",
          state: level,
        },
      ]),
    );
    for (const banner of banners) {
      assert.deepEqual(banner.visibility[0], {
        condition: "state",
        entity: "binary_sensor.dpc_roma_tomorrow_hydrogeological_risk",
        state: "on",
      });
      assert.equal(banner.hide_state, true);
    }
  });

  it("always shows the tile of a risk whose level is disabled", () => {
    const hass = homeAssistant();
    delete hass.entities["sensor.dpc_roma_today_hydraulic_risk_level"];
    const view = generateView({ device_id: "roma" }, hass);

    // The risk is all the dashboard has of it, whether it is on or off, while it has data
    assert.deepEqual(cardsFor(view, "binary_sensor.dpc_roma_today_hydraulic_risk"), [
      {
        type: "tile",
        entity: "binary_sensor.dpc_roma_today_hydraulic_risk",
        name: { type: "entity" },
        // Two by two, sized by their grid
        visibility: [
          {
            condition: "state",
            entity: "binary_sensor.dpc_roma_today_hydraulic_risk",
            state_not: ["unknown", "unavailable"],
          },
        ],
      },
    ]);
  });

  it("shows the risks of a place that shows only them", () => {
    const hass = homeAssistant();
    for (const [id, entry] of Object.entries(hass.entities)) {
      if (!id.startsWith("binary_sensor.") || entry.device_id !== "roma-today") {
        delete hass.entities[id];
      }
    }
    const view = generateView({ device_id: "roma" }, hass);

    // The place, without its sensors, has nothing to show: no section
    assert.deepEqual(
      view.sections.map((section) =>
        section.cards.flatMap(inGrid).map((card) => card.heading ?? card.entity),
      ),
      [
        [
          "Today",
          "binary_sensor.dpc_roma_today_hydraulic_risk",
          "binary_sensor.dpc_roma_today_thunderstorm_risk",
          "binary_sensor.dpc_roma_today_hydrogeological_risk",
        ],
      ],
    );
  });

  it("shows tiles of the risks on before the alert card has its options", () => {
    // The alert card of 2026.10 ignores the name, alert_color and hide_state
    const hass = homeAssistant({ version: "2026.10.4" });
    const view = generateView({ device_id: "roma" }, hass);
    const banners = cardsFor(view, "binary_sensor.dpc_roma_tomorrow_hydrogeological_risk");

    assert.deepEqual(
      banners.map((card) => [card.type, card.color, card.visibility[1].state]),
      Object.entries(ALERT_COLORS).map(([state, color]) => ["tile", color, state]),
    );
    for (const banner of banners) {
      assert.deepEqual(banner.name, { type: "entity" });
      assert.equal(banner.hide_state, true);
      assert.deepEqual(banner.visibility[0], {
        condition: "state",
        entity: "binary_sensor.dpc_roma_tomorrow_hydrogeological_risk",
        state: "on",
      });
    }
  });

  it("shows the precipitation, the phenomena and the maps of each day", () => {
    const view = generateView({ device_id: "roma" }, homeAssistant());
    const [, today, tomorrow, afterTomorrow] = inOneColumn(view);

    assert.deepEqual(
      colorsOf(view, "sensor.dpc_roma_after_tomorrow_precipitation"),
      PRECIPITATION_COLORS,
    );
    // Green without phenomena, as no alert; any other number without a color
    assert.deepEqual(colorsOf(view, "sensor.dpc_roma_today_nearby_phenomena"), {
      0: "#90c985",
    });
    assert.deepEqual(
      cardsFor(view, "sensor.dpc_roma_today_nearby_phenomena").at(-1)?.visibility[0],
      {
        condition: "state",
        entity: "sensor.dpc_roma_today_nearby_phenomena",
        state_not: [...Object.keys(NEARBY_PHENOMENA_COLORS), "unknown", "unavailable"],
      },
    );
    // The phenomena of each day on the map of the day
    assert.deepEqual(today.cards.find((card) => card.type === "map").entities, [
      { entity: "geo_location.dpc_roma_today_isolated_thunderstorms_sse", label_mode: "icon" },
    ]);
    assert.deepEqual(tomorrow.cards.find((card) => card.type === "map").entities, [
      { entity: "geo_location.dpc_roma_tomorrow_moderate_sea_sw", label_mode: "icon" },
    ]);
    assert.equal(
      afterTomorrow.cards.find((card) => card.type === "map"),
      undefined,
    );
    const withData = (entity) => ({
      condition: "state",
      entity,
      state_not: ["unknown", "unavailable"],
    });
    const withoutData = (entity) => ({
      condition: "state",
      entity,
      state: ["unknown", "unavailable"],
    });
    const picturesOf = (section) =>
      section.cards
        .flatMap(inGrid)
        .filter((card) => card.type === "picture-entity")
        .map((card) => [card.entity, card.visibility]);
    // Each map, then the legends below, while they have data
    assert.deepEqual(picturesOf(today), [
      ["image.dpc_roma_today_criticality_map", [withData("image.dpc_roma_today_criticality_map")]],
      ["image.dpc_roma_today_vigilance_map", [withData("image.dpc_roma_today_vigilance_map")]],
      [
        "image.dpc_roma_today_criticality_legend",
        [withData("image.dpc_roma_today_criticality_legend")],
      ],
      [
        "image.dpc_roma_today_vigilance_legend",
        [withData("image.dpc_roma_today_vigilance_legend")],
      ],
    ]);
    // Only the vigilance bulletin covers the day after tomorrow
    assert.deepEqual(picturesOf(afterTomorrow), [
      [
        "image.dpc_roma_after_tomorrow_vigilance_map",
        [withData("image.dpc_roma_after_tomorrow_vigilance_map")],
      ],
      [
        "image.dpc_roma_after_tomorrow_vigilance_legend",
        [withData("image.dpc_roma_after_tomorrow_vigilance_legend")],
      ],
    ]);
    // Drawn, without a name over the legend
    for (const entity of [
      "image.dpc_roma_after_tomorrow_vigilance_map",
      "image.dpc_roma_after_tomorrow_vigilance_legend",
    ]) {
      const [drawn] = cardsFor(view, entity);
      assert.equal(drawn.show_name, false);
      assert.equal(drawn.name, undefined);
      // Whole, even as tall as a taller map beside it
      assert.equal(drawn.fit_mode, "contain");
    }
    // The previews of DPC, named, of today and tomorrow only
    const milano = generateView({ device_id: "milano" }, homeAssistant());
    const [preview] = cardsFor(milano, "image.dpc_milano_today_criticality_map");
    assert.equal(preview.show_name, undefined);
    assert.equal(preview.fit_mode, "contain");
    assert.deepEqual(picturesOf(inOneColumn(milano)[3]), []);
    assert.deepEqual(picturesOf(inOneColumn(milano)[1]), [
      [
        "image.dpc_milano_today_criticality_map",
        [withData("image.dpc_milano_today_criticality_map")],
      ],
      ["image.dpc_milano_today_vigilance_map", [withData("image.dpc_milano_today_vigilance_map")]],
    ]);
  });

  it("shows the zones and bulletins in the section of the place", () => {
    const view = generateView({ device_id: "roma" }, homeAssistant());
    const [place] = inOneColumn(view);

    // While they have data
    assert.deepEqual(cardsFor(view, "sensor.dpc_roma_alert_zone")[0].visibility[0], {
      condition: "state",
      entity: "sensor.dpc_roma_alert_zone",
      state_not: ["unknown", "unavailable"],
    });

    assert.deepEqual(
      place.cards
        .filter((card) => card.type === "tile" && !card.entity.includes("highest"))
        .map((card) => card.entity)
        .filter((entity) => !entity.includes("after_tomorrow")),
      [
        "sensor.dpc_roma_alert_zone",
        "sensor.dpc_roma_vigilance_zone",
        "sensor.dpc_roma_criticality_bulletin",
        "sensor.dpc_roma_vigilance_bulletin",
        "sensor.dpc_roma_criticality_valid_until",
        "sensor.dpc_roma_vigilance_valid_until",
      ],
    );
  });

  it("leaves out the cards of the entities that are disabled", () => {
    const hass = homeAssistant();
    for (const id of Object.keys(hass.entities)) {
      if (id.startsWith("image.") || id.endsWith("_zone")) delete hass.entities[id];
    }

    const view = generateView({ device_id: "roma" }, hass);

    assert.equal(cardsOf(view).filter((card) => card.type === "picture-entity").length, 0);
    assert.equal(cardsOf(view).filter((card) => card.entity?.endsWith("_zone")).length, 0);
  });

  it("shows each section while any of its entities has data", () => {
    const view = generateView({ device_id: "roma" }, homeAssistant());
    const [, today, , afterTomorrow] = inOneColumn(view);

    // After midnight, until the next bulletin, the day after tomorrow has no
    // data: none of its cards shows, and the section neither
    const noData = (entity) => ({
      condition: "state",
      entity,
      state_not: ["unknown", "unavailable"],
    });
    assert.deepEqual(afterTomorrow.visibility[0], {
      condition: "or",
      conditions: [
        // In the order of the cards, those in a stack too
        noData("image.dpc_roma_after_tomorrow_vigilance_map"),
        noData("sensor.dpc_roma_after_tomorrow_precipitation"),
        noData("sensor.dpc_roma_after_tomorrow_nearby_phenomena"),
        noData("image.dpc_roma_after_tomorrow_vigilance_legend"),
      ],
    });
    // Each entity once, those of the cards of the map and two by two too
    const conditions = today.visibility[0].conditions.map((condition) => condition.entity);
    assert.equal(conditions.length, new Set(conditions).size);
    assert.ok(conditions.includes("sensor.dpc_roma_today_alert"));
    assert.ok(conditions.includes("geo_location.dpc_roma_today_isolated_thunderstorms_sse"));
    assert.ok(view.sections.every((section) => section.visibility));
  });

  it("shows the day after tomorrow below the place in a wide window", () => {
    const view = generateView({ device_id: "roma" }, homeAssistant());
    const [place, today, tomorrow, afterTomorrow] = inOneColumn(view);
    const wide = { condition: "screen", media_query: "(width >= 1088px)" };
    const narrow = { condition: "screen", media_query: "(width < 1088px)" };
    const ownCards = place.cards.slice(
      0,
      place.cards.findIndex((card) => card.heading !== "Roma" && card.type === "heading"),
    );
    const below = place.cards.slice(ownCards.length);

    // In a wide window, the sections of the place and of the first two days
    // stand in a row: the day after tomorrow, with a single map, follows the place
    // rather than standing alone below the tallest day
    assert.equal(view.max_columns, 4);
    assert.deepEqual(
      [today, tomorrow].map((section) => section.cards[0].heading),
      ["Today", "Tomorrow"],
    );
    assert.deepEqual(
      below,
      afterTomorrow.cards.map((card, index) => ({
        ...card,
        visibility: [
          // Its heading, while the day has data, as its section
          ...(index === 0 ? afterTomorrow.visibility.slice(0, -1) : []),
          ...(card.visibility ?? []),
          wide,
        ],
      })),
    );
    assert.ok(ownCards.every((card) => !card.visibility?.includes(wide)));
    // In a narrower window, its own section, after the other days
    assert.deepEqual(afterTomorrow.visibility.at(-1), narrow);
    assert.ok([place, today, tomorrow].every((section) => !section.visibility.includes(narrow)));
    // The section of the place shows while any of its days has data too
    assert.ok(
      place.visibility[0].conditions.some(
        (condition) => condition.entity === "sensor.dpc_roma_after_tomorrow_precipitation",
      ),
    );
  });

  /**
   * Answer the media queries of the browser for a test, as a screen whose main
   * pointer is a finger or not; Node has no `matchMedia`.
   */
  const withPointer = (t, coarse) => {
    globalThis.matchMedia = (query) => ({ matches: coarse && query === "(pointer: coarse)" });
    t.after(() => delete globalThis.matchMedia);
  };

  it("has three columns at most on a touch screen, as the dashboards of Home Assistant", (t) => {
    withPointer(t, true);

    const view = generateView({ device_id: "roma" }, homeAssistant());

    assert.equal(view.max_columns, 3);
    // Today in one column, as tomorrow
    assert.deepEqual(
      view.sections.map((section) => [section.cards[0].heading, section.column_span]),
      [
        ["Roma", undefined],
        ["Today", undefined],
        ["Tomorrow", undefined],
        ["Day after tomorrow", undefined],
      ],
    );
  });

  it("shows today across two columns on touch when tomorrow is not shown", (t) => {
    withPointer(t, true);
    const hass = homeAssistant();
    for (const [id, entry] of Object.entries(hass.entities)) {
      if (entry.device_id === "roma-tomorrow") delete hass.entities[id];
    }

    const view = generateView({ device_id: "roma" }, hass);
    const wideToday = view.sections.find((section) => section.column_span === 2);
    const today = view.sections.find(
      (section) => section.cards[0].heading === "Today" && !section.column_span,
    );
    const place = view.sections[0];
    const afterTomorrowHeading = place.cards.find(
      (card) => card.heading === "Day after tomorrow",
    );

    assert.equal(view.max_columns, 3);
    assert.equal(wideToday.cards[0].heading, "Today");
    assert.equal(wideToday.visibility.at(-1).media_query, "(width >= 1344px)");
    assert.equal(today.visibility.at(-1).media_query, "(width < 1344px)");
    assert.equal(afterTomorrowHeading.visibility.at(-1).media_query, "(width >= 1344px)");
    assert.equal(
      view.sections.find((section) => section.cards[0].heading === "Day after tomorrow")
        .visibility.at(-1).media_query,
      "(width < 1344px)",
    );
  });

  it("has four columns with a mouse", (t) => {
    withPointer(t, false);

    const view = generateView({ device_id: "roma" }, homeAssistant());

    assert.equal(view.max_columns, 4);
    assert.equal(view.sections[1].column_span, 2);
  });

  it("shows today across two columns of the view on a wide screen", () => {
    const view = generateView({ device_id: "roma" }, homeAssistant());
    const [place, wide, today, tomorrow, afterTomorrow] = view.sections;
    // Four columns of the view of at least 320 px, 32 px apart and from its
    // sides, beside the open sidebar of 256 px
    const on = { condition: "screen", media_query: "(width >= 1696px)" };
    const off = { condition: "screen", media_query: "(width < 1696px)" };

    // Only today, before its section in one column
    assert.deepEqual(
      view.sections.map((section) => [section.cards[0].heading, section.column_span]),
      [
        ["Roma", undefined],
        ["Today", 2],
        ["Today", undefined],
        ["Tomorrow", undefined],
        ["Day after tomorrow", undefined],
      ],
    );
    // Each while today has data, on its own screens
    assert.deepEqual(wide.visibility, [...today.visibility.slice(0, -1), on]);
    assert.deepEqual(today.visibility.at(-1), off);
    assert.ok(
      [place, tomorrow, afterTomorrow].every(
        (section) => !section.visibility.includes(on) && !section.visibility.includes(off),
      ),
    );
    // The map of the phenomena across two columns is built only on its
    // screens, as tall as in a section; in one column, it keeps its rows
    const [map] = wide.cards[1].cards.filter((card) => card.type === "conditional");
    assert.deepEqual(map.conditions, [on]);
    assert.equal(map.card.aspect_ratio, "512:248");
    assert.equal(today.cards.find((card) => card.type === "map").aspect_ratio, undefined);
  });

  it("counts the sidebar of the user in the width of a wide screen", () => {
    const screenOf = (hass) =>
      generateView({ device_id: "roma" }, hass).sections[1].visibility.at(-1);

    assert.equal(
      screenOf({ ...homeAssistant(), dockedSidebar: "auto" }).media_query,
      "(width >= 1496px)",
    );
    assert.equal(
      screenOf({ ...homeAssistant(), dockedSidebar: "always_hidden" }).media_query,
      "(width >= 1440px)",
    );
    assert.equal(
      screenOf({ ...homeAssistant(), dockedSidebar: "docked", kioskMode: true }).media_query,
      "(width >= 1440px)",
    );
  });

  it("shows the maps of today in its first column and its tiles in the second", () => {
    const view = generateView({ device_id: "roma" }, homeAssistant());
    const [, wide] = view.sections;
    const [heading, maps, second] = wide.cards;
    const [summary, tiles] = second.cards;
    const entitiesOf = (cards) => [...new Set(cards.map((card) => card.entity ?? card.type))];

    // The heading across both
    assert.equal(heading.heading, "Today");
    assert.equal(heading.grid_options, undefined);
    assert.deepEqual(
      [maps, second].map((column) => [column.type, column.grid_options]),
      [
        ["vertical-stack", { columns: 12 }],
        ["vertical-stack", { columns: 12 }],
      ],
    );
    // All two by two, as wide as each other: the alert and the criticality on
    // top, then the risks and the other tiles
    assert.deepEqual(
      [summary, tiles].map((grid) => [grid.type, grid.columns, grid.square]),
      [
        ["grid", 2, false],
        ["grid", 2, false],
      ],
    );
    assert.deepEqual(entitiesOf(summary.cards), [
      "sensor.dpc_roma_today_alert",
      "sensor.dpc_roma_today_criticality",
    ]);
    assert.deepEqual(entitiesOf(tiles.cards), [
      "binary_sensor.dpc_roma_today_hydraulic_risk",
      "sensor.dpc_roma_today_hydraulic_risk_level",
      "binary_sensor.dpc_roma_today_thunderstorm_risk",
      "sensor.dpc_roma_today_thunderstorm_risk_level",
      "binary_sensor.dpc_roma_today_hydrogeological_risk",
      "sensor.dpc_roma_today_hydrogeological_risk_level",
      "sensor.dpc_roma_today_precipitation",
      "sensor.dpc_roma_today_nearby_phenomena",
    ]);
    // In the colors of their states, sized by the grid, as in one column
    assert.deepEqual(
      tiles.cards.filter((card) => card.entity === "sensor.dpc_roma_today_precipitation"),
      cardsFor(view, "sensor.dpc_roma_today_precipitation"),
    );
    assert.ok(tiles.cards.every((card) => card.grid_options === undefined));
    // The maps side by side, as tall as each other, whole; their legends
    // below, side by side too
    const [mapRow, legendRow, phenomena] = maps.cards;
    assert.deepEqual(
      [mapRow, legendRow].map((row) => [row.type, row.columns, row.square, entitiesOf(row.cards)]),
      [
        [
          "grid",
          2,
          false,
          ["image.dpc_roma_today_criticality_map", "image.dpc_roma_today_vigilance_map"],
        ],
        [
          "grid",
          2,
          false,
          ["image.dpc_roma_today_criticality_legend", "image.dpc_roma_today_vigilance_legend"],
        ],
      ],
    );
    // Each hidden without data, the other keeping its half of the row
    for (const picture of [...mapRow.cards, ...legendRow.cards]) {
      assert.equal(picture.fit_mode, "contain");
      assert.equal(picture.grid_options, undefined);
      assert.deepEqual(picture.visibility, [
        { condition: "state", entity: picture.entity, state_not: ["unknown", "unavailable"] },
      ]);
    }
    // Then the phenomena
    assert.deepEqual(phenomena.card.entities, [
      { entity: "geo_location.dpc_roma_today_isolated_thunderstorms_sse", label_mode: "icon" },
    ]);
    assert.equal(phenomena.card.grid_options, undefined);
  });

  it("puts the banner of each risk on beside its level", () => {
    const view = generateView({ device_id: "roma" }, homeAssistant());
    const [, { cards: tiles }] = inOneColumn(view)[1].cards.at(-1).cards;
    const risk = "binary_sensor.dpc_roma_today_thunderstorm_risk";
    const level = "sensor.dpc_roma_today_thunderstorm_risk_level";
    const banners = tiles.filter((card) => card.entity === risk);
    const levels = tiles.filter((card) => card.entity === level);
    const whileRisk = (card) => card.visibility.find((condition) => condition.entity === risk);

    // The level twice, in the colors of its states: right after the banner
    // while the risk is on, after the banners and levels of every risk on
    // while it is not, so that each banner and its level start a row
    assert.deepEqual(levels.map(whileRisk), [
      ...Array(5).fill({ condition: "state", entity: risk, state: "on" }),
      ...Array(5).fill({ condition: "state", entity: risk, state_not: "on" }),
    ]);
    assert.equal(tiles.indexOf(levels[0]), tiles.indexOf(banners.at(-1)) + 1);
    assert.ok(
      tiles.indexOf(levels[5]) >
        tiles.findLastIndex(
          (card) => whileRisk(card)?.state === "on" || card.entity.startsWith("binary_sensor."),
        ),
    );
    assert.deepEqual(
      levels.slice(0, 5).map((card) => [card.color, card.visibility[0]]),
      levels.slice(5).map((card) => [card.color, card.visibility[0]]),
    );
  });

  it("puts the tiles of the risks without their level with the other tiles", () => {
    const hass = homeAssistant();
    delete hass.entities["sensor.dpc_roma_today_hydraulic_risk_level"];
    const view = generateView({ device_id: "roma" }, hass);
    const [summary, tiles] = view.sections[1].cards[2].cards;
    const entities = [...new Set(tiles.cards.map((card) => card.entity))];

    // The alert and the criticality on top, then the banners of the other
    // risks beside their levels, then its tile, on or off, before the others
    assert.deepEqual(
      summary.cards
        .map((card) => card.entity)
        .filter((entity, index, all) => all.indexOf(entity) === index),
      ["sensor.dpc_roma_today_alert", "sensor.dpc_roma_today_criticality"],
    );
    assert.deepEqual(entities, [
      "binary_sensor.dpc_roma_today_thunderstorm_risk",
      "sensor.dpc_roma_today_thunderstorm_risk_level",
      "binary_sensor.dpc_roma_today_hydrogeological_risk",
      "sensor.dpc_roma_today_hydrogeological_risk_level",
      "binary_sensor.dpc_roma_today_hydraulic_risk",
      "sensor.dpc_roma_today_precipitation",
      "sensor.dpc_roma_today_nearby_phenomena",
    ]);
    const hydraulic = tiles.cards.filter(
      (card) => card.entity === "binary_sensor.dpc_roma_today_hydraulic_risk",
    );
    assert.deepEqual(
      hydraulic.map((card) => card.type),
      ["tile"],
    );
    // After the levels of the risks off
    assert.ok(
      tiles.cards.indexOf(hydraulic[0]) >
        tiles.cards.findLastIndex((card) => card.entity.endsWith("_risk_level")),
    );
  });

  it("leaves today in one column without its maps", () => {
    const hass = homeAssistant();
    for (const id of Object.keys(hass.entities)) {
      const today = hass.entities[id].device_id === "roma-today";
      if (today && (id.startsWith("image.") || id.startsWith("geo_location."))) {
        delete hass.entities[id];
      }
    }
    const view = generateView({ device_id: "roma" }, hass);

    assert.ok(view.sections.every((section) => !section.column_span));
    assert.ok(
      view.sections.every((section) => !section.visibility.at(-1).media_query?.includes("1696")),
    );
  });

  it("shows the maps of today in its first column without phenomena", () => {
    const hass = homeAssistant();
    delete hass.entities["geo_location.dpc_roma_today_isolated_thunderstorms_sse"];
    delete hass.entities["image.dpc_roma_today_vigilance_legend"];
    const [, wide] = generateView({ device_id: "roma" }, hass).sections;
    const [mapRow, legendRow, ...others] = wide.cards[1].cards;

    assert.deepEqual(others, []);
    assert.deepEqual(
      [mapRow, legendRow].map((row) => row.cards.map((card) => card.entity)),
      [
        ["image.dpc_roma_today_criticality_map", "image.dpc_roma_today_vigilance_map"],
        ["image.dpc_roma_today_criticality_legend"],
      ],
    );
  });

  it("shows tomorrow in one column when the place does not show today", () => {
    const hass = homeAssistant();
    for (const [id, entry] of Object.entries(hass.entities)) {
      if (entry.device_id === "roma-today") delete hass.entities[id];
    }
    const view = generateView({ device_id: "roma" }, hass);

    assert.ok(view.sections.every((section) => !section.column_span));
  });

  it("leaves the sections that fit in a row as they are", () => {
    const sections = [1, 2, 3].map((index) => ({
      type: "grid",
      cards: [{ type: "heading", heading: String(index) }],
    }));
    assert.equal(lastDayBelowPlace(sections), sections);
  });

  it("leaves a section without entities as it is", () => {
    const section = { type: "grid", cards: [{ type: "heading", heading: "Roma" }] };
    assert.equal(shownWithData(section), section);
  });

  it("shows the maps of a day with both on top, then its cards two by two", () => {
    const view = generateView({ device_id: "roma" }, homeAssistant());
    const today = inOneColumn(view)[1];
    const [heading, pictures, phenomena, tiles, ...others] = today.cards;
    const [mapRow, legendRow] = pictures.cards;
    const entitiesOf = (cards) => [...new Set(cards.map((card) => card.entity))];

    assert.equal(heading.heading, "Today");
    assert.deepEqual(others, []);
    // The maps across the section, each in half of it, even while the other
    // is hidden; then their legends, then the phenomena
    assert.deepEqual(
      [pictures.type, pictures.grid_options, pictures.cards.length],
      ["vertical-stack", { columns: 12 }, 2],
    );
    assert.deepEqual(
      [mapRow, legendRow].map((row) => [row.type, row.columns, entitiesOf(row.cards)]),
      [
        ["grid", 2, ["image.dpc_roma_today_criticality_map", "image.dpc_roma_today_vigilance_map"]],
        [
          "grid",
          2,
          ["image.dpc_roma_today_criticality_legend", "image.dpc_roma_today_vigilance_legend"],
        ],
      ],
    );
    assert.equal(phenomena.type, "map");
    // All the other cards as wide as each other: the alert and the
    // criticality in a grid on top, the risks and the other tiles in another
    assert.deepEqual(
      [tiles.type, tiles.grid_options, tiles.cards.map((grid) => grid.type)],
      ["vertical-stack", { columns: 12 }, ["grid", "grid"]],
    );
    assert.deepEqual(
      tiles.cards.map((grid) => entitiesOf(grid.cards)),
      [
        ["sensor.dpc_roma_today_alert", "sensor.dpc_roma_today_criticality"],
        [
          "binary_sensor.dpc_roma_today_hydraulic_risk",
          "sensor.dpc_roma_today_hydraulic_risk_level",
          "binary_sensor.dpc_roma_today_thunderstorm_risk",
          "sensor.dpc_roma_today_thunderstorm_risk_level",
          "binary_sensor.dpc_roma_today_hydrogeological_risk",
          "sensor.dpc_roma_today_hydrogeological_risk_level",
          "sensor.dpc_roma_today_precipitation",
          "sensor.dpc_roma_today_nearby_phenomena",
        ],
      ],
    );
  });

  it("stacks the cards after the map beside the only map of a day", () => {
    const view = generateView({ device_id: "roma" }, homeAssistant());
    const [, , , afterTomorrow] = inOneColumn(view);
    const map = "image.dpc_roma_after_tomorrow_vigilance_map";
    const withData = { condition: "state", entity: map, state_not: ["unknown", "unavailable"] };
    const withoutData = { condition: "state", entity: map, state: ["unknown", "unavailable"] };
    const [heading, picture, stack, legend, ...inGrid] = afterTomorrow.cards;

    // The day after tomorrow has a single map, the vigilance map drawn
    assert.equal(heading.heading, "Day after tomorrow");
    assert.deepEqual([picture.entity, legend.entity], [map, `${map.slice(0, -4)}_legend`]);
    assert.ok(inGrid.every((card) => card.type === "tile"));
    // A map takes a single row as tall as its picture: the stack goes beside it
    assert.deepEqual(stack.grid_options, { columns: 6 });
    assert.deepEqual(stack.visibility, [withData]);
    assert.deepEqual(
      [...new Set(stack.cards.map((card) => card.entity))],
      [
        "sensor.dpc_roma_after_tomorrow_precipitation",
        "sensor.dpc_roma_after_tomorrow_nearby_phenomena",
      ],
    );
    // In the stack, the cards keep their colors and take its whole width
    assert.deepEqual(
      stack.cards,
      inGrid.map(({ grid_options, visibility, ...card }) => ({
        ...card,
        visibility: visibility.slice(0, -1),
      })),
    );
    // In the grid, the same cards show while the map does not
    for (const card of inGrid) {
      assert.equal(card.visibility[0].entity, card.entity);
      assert.deepEqual(card.visibility[1], withoutData);
    }
  });

  it("stacks the cards beside the map of today without the other", () => {
    const hass = homeAssistant();
    delete hass.entities["image.dpc_roma_today_vigilance_map"];
    const view = generateView({ device_id: "roma" }, hass);
    const [, today] = inOneColumn(view);
    const criticality = "image.dpc_roma_today_criticality_map";
    const noData = ["unknown", "unavailable"];
    const [heading, banners, map, stack] = today.cards;

    // The banners, the alert and the criticality two by two, then the map
    assert.equal(heading.heading, "Today");
    assert.equal(banners.cards[0].type, "grid");
    assert.equal(map.entity, criticality);
    assert.deepEqual(stack.visibility, [
      { condition: "state", entity: criticality, state_not: noData },
    ]);
    assert.deepEqual(cardsFor(view, "sensor.dpc_roma_today_nearby_phenomena")[0].visibility[1], {
      condition: "state",
      entity: criticality,
      state: noData,
    });
  });

  it("names the days and the entities in the language of the user", async () => {
    const hass = await withTexts(portuguese(homeAssistant()));
    const view = generateView({ device_id: "roma" }, hass);
    const [, today] = inOneColumn(view);

    assert.equal(today.cards[0].heading, "Hoje");
    assert.equal(cardsFor(view, "sensor.dpc_roma_today_precipitation")[0].name, "Precipitação");
    // The previews of DPC; the maps drawn have no name
    const milano = generateView({ device_id: "milano" }, hass);
    assert.equal(
      cardsFor(milano, "image.dpc_milano_today_criticality_map")[0].name,
      "Mapa de criticidade",
    );
    assert.equal(cardsFor(view, "image.dpc_roma_today_criticality_map")[0].name, undefined);
    assert.equal(
      cardsFor(view, "binary_sensor.dpc_roma_today_hydraulic_risk")[0].name,
      "Risco hidráulico",
    );
    // Without a text, as Home Assistant names the entity
    assert.deepEqual(cardsFor(view, "sensor.dpc_roma_today_alert")[0].name, { type: "entity" });
    assert.equal(cardsFor(milano, "image.dpc_milano_today_vigilance_map")[0].name, undefined);
  });

  it("keeps the name the user gave a day", async () => {
    const hass = await withTexts(portuguese(homeAssistant()));
    hass.devices["roma-tomorrow"].name_by_user = "Roma · Domani";

    assert.equal(dayName(hass, findPlaces(hass)[1], "tomorrow"), "Domani");
    // A text of a day without the place is taken whole
    const other = { ...hass, localize: () => "Amanhã" };
    assert.equal(dayName(other, findPlaces(other)[1], "today"), "Amanhã");
  });

  it("names as Home Assistant does without the texts of the integration", async () => {
    const hass = homeAssistant();
    assert.equal(await withTexts(hass), hass);
    assert.equal(entityName(hass, "sensor.dpc_roma_today_precipitation"), undefined);
    assert.equal(entityName(hass, "sensor.not_in_the_registry"), undefined);
    assert.equal(translated(hass, "device.today.name"), undefined);
    assert.equal(dayName(hass, findPlaces(hass)[1], "today"), "Today");
  });

  it("asks for a place when the device is gone", () => {
    const view = generateView({ device_id: "gone" }, homeAssistant());

    assert.equal(view.cards[0].type, "markdown");
  });
});

describe("helpers", () => {
  it("compares versions of Home Assistant", () => {
    const hass = (version) => ({ config: { version } });
    assert.equal(isAtLeast(hass("2026.9.0"), [2026, 9]), true);
    assert.equal(isAtLeast(hass("2026.12.0.dev0"), [2026, 9]), true);
    assert.equal(isAtLeast(hass("2027.1.0"), [2026, 9]), true);
    assert.equal(isAtLeast(hass("2026.8.3"), [2026, 9]), false);
    assert.equal(isAtLeast(hass("2025.12.0"), [2026, 9]), false);
  });

  it("finds the texts of a language, its base language, or English", () => {
    assert.equal(textsIn("it").bulletins, "Bollettini");
    assert.equal(textsIn("it-CH").bulletins, "Bollettini");
    assert.equal(textsIn("pt").bulletins, "Boletins");
    assert.equal(textsIn("ja").bulletins, "Bulletins");
    assert.equal(textsIn(undefined).bulletins, "Bulletins");
    // Chinese in any script or region: the simplified texts
    assert.equal(textsIn("zh-Hant").bulletins, "公报");
    assert.equal(textsIn("uk").bulletins, "Бюлетені");
  });

  it("localizes the dashboard creation suggestion", () => {
    assert.deepEqual(dashboardSuggestion("pt-BR"), {
      title: "Defesa Civil",
      icon: "mdi:shield-alert",
    });
    assert.deepEqual(dashboardSuggestion("it"), {
      title: "Dipartimento Protezione Civile",
      icon: "mdi:shield-alert",
    });
    assert.deepEqual(dashboardSuggestion("fr").title, "Département de la Protection civile");
    assert.deepEqual(dashboardSuggestion("de").title, "Zivilschutzabteilung");
    assert.deepEqual(dashboardSuggestion("es").title, "Departamento de Protección Civil");
    assert.deepEqual(dashboardSuggestion("en").title, "Civil Protection Department");
    assert.deepEqual(dashboardSuggestion("ar").title, "إدارة الحماية المدنية");
    assert.deepEqual(dashboardSuggestion("hi").title, "नागरिक सुरक्षा विभाग");
  });

  it("makes URL paths of names", () => {
    assert.equal(slugify("Città di Castello"), "citta-di-castello");
    state_not: ["green", "yellow", "orange", "red", "unknown", "unavailable"],
      assert.equal(slugify("—"), "dpc");
  });

  it("has the colors of DPC for the highest alert, as for the alert of a day", () => {
    assert.deepEqual(Object.values(HIGHEST_ALERT_COLORS), Object.values(ALERT_COLORS));
    assert.equal(CRITICALITY_COLORS.absent, ALERT_COLORS.green);
  });

  it("colors a card by state with a fallback for the other states", () => {
    const cards = colorByState({ type: "alert" }, "binary_sensor.x", { on: "red" }, "alert_color");

    assert.deepEqual(cards, [
      {
        type: "alert",
        alert_color: "red",
        visibility: [{ condition: "state", entity: "binary_sensor.x", state: "on" }],
      },
      {
        type: "alert",
        visibility: [
          {
            condition: "state",
            entity: "binary_sensor.x",
            state_not: ["on", "unknown", "unavailable"],
          },
        ],
      },
    ]);
  });
});
