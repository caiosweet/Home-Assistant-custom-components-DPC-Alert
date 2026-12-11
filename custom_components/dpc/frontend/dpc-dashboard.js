// @ts-check
/**
 * The DPC Alert dashboard: the alerts and the weather vigilance of every place
 * of the DPC Alert integration, built from the native cards of Home Assistant.
 *
 * It is a dashboard strategy: Home Assistant runs it when the dashboard opens,
 * and again when entities or devices are added or removed, such as the
 * phenomena of a new bulletin. Users add it from Settings → Dashboards → Add
 * dashboard → Community dashboards. The integration serves this file and has
 * the frontend load it (custom_components/dpc/dashboard.py).
 *
 * The entities are found by their translation key and the day of their
 * device, never by their entity ID, which users can rename. A place is a
 * device; each of its days is a device linked to it (`via_device_id`).
 */

/**
 * @typedef {object} EntityEntry The registry entry of an entity, as the frontend has it.
 * @property {string} entity_id
 * @property {string} platform The integration of the entity.
 * @property {string | null} [device_id]
 * @property {string | null} [translation_key]
 * @property {boolean} [hidden]
 *
 * @typedef {object} DeviceEntry The registry entry of a device: a DPC place or a day of it.
 * @property {string} id
 * @property {string | null} [name]
 * @property {string | null} [name_by_user]
 * @property {Array<Array<string | number>>} [identifiers] e.g. [["dpc", "41.9_12.5-today"]]
 * @property {string | null} [via_device_id] The place of a day.
 *
 * @typedef {object} PlaceEntity An entity of a place, and its day.
 * @property {EntityEntry} entry
 * @property {string | null} day "today", "tomorrow" or "aftertomorrow"; null for the place.
 *
 * @typedef {object} Hass The parts of the Home Assistant object the strategy reads.
 * @property {Record<string, EntityEntry>} entities
 * @property {Record<string, DeviceEntry>} devices
 * @property {{ version: string, language?: string }} config The language
 *   is that of the server, which names the entities and draws the maps.
 * @property {{ language: string }} [locale]
 * @property {string} [language]
 * @property {(key: string, values?: Record<string, string>) => string} [localize]
 *   The texts of the frontend, in the language of the user.
 * @property {(category: string, integration: string) => Promise<Hass["localize"]>} [loadBackendTranslation]
 *   Load texts of an integration into the frontend, and return them with the others.
 * @property {"docked" | "auto" | "always_hidden"} [dockedSidebar] The sidebar of the user:
 *   open, collapsed to its icons or hidden.
 * @property {boolean} [kioskMode] Whether Home Assistant is shown without its sidebar.
 *
 * @typedef {Record<string, any>} Card A card configuration.
 * @typedef {{ type: string, cards: Card[], column_span?: number, visibility?: Card[] }} Section
 *   A section of a sections view.
 *
 * @typedef {object} DayMap A map of a bulletin on a day.
 * @property {string} entity Its image entity: the preview of DPC or the map
 *   the integration draws, as the place chooses.
 * @property {boolean} drawn Whether the integration draws it.
 */

/** The integration whose entities the dashboard shows. */
export const PLATFORM = "dpc";

/** The name of the strategy, `custom:dpc-alert` in a dashboard or a view. */
export const STRATEGY = "dpc-alert";

/** The icon of a place, in the dashboard and in the card. */
export const ICON = "mdi:shield-alert";

/** The days of the bulletins, as the identifiers of the devices of the days end. */
export const DAYS = ["today", "tomorrow", "aftertomorrow"];

/** The binary sensors of the risks of a day, by translation key. */
export const RISK_SENSORS = ["hydraulic_risk", "thunderstorm_risk", "hydrogeological_risk"];

/** The criticalities of a day with an alert, and the risks its map shows. */
const CRITICALITIES = ["ordinary", "moderate", "high"];
const RISKS = ["hydraulic", "thunderstorms", "hydrogeological"];

/** The colors of the alert levels on the DPC criticality map: none, yellow, orange, red. */
const DPC_ALERT_COLORS = ["#90c985", "#f8f865", "#f0bf01", "#fd6767"];

/**
 * The colors of the precipitation, none to very heavy.
 *
 * The scale of the alerts, green to red, so that a level reads the same
 * whatever it measures: the vigilance map draws them in blues and purples, and
 * no precipitation in a white that a light theme does not show. None is green,
 * as no alert; heavy and very heavy are both red, the last color of the scale.
 */
const DPC_PRECIPITATION_COLORS = [...DPC_ALERT_COLORS, DPC_ALERT_COLORS[3]];

/** Color of each state of the alert of a day, and of the level of each risk. */
export const ALERT_COLORS = Object.fromEntries(
  ["green", "yellow", "orange", "red"].map((level, index) => [level, DPC_ALERT_COLORS[index]]),
);

/** Color of each state of the highest alert of a place: 1 to 4. */
export const HIGHEST_ALERT_COLORS = Object.fromEntries(
  DPC_ALERT_COLORS.map((color, index) => [String(index + 1), color]),
);

/** Color of each state of the criticality of a day: the color of its level. */
export const CRITICALITY_COLORS = Object.fromEntries([
  ["absent", DPC_ALERT_COLORS[0]],
  ...CRITICALITIES.flatMap((criticality, index) =>
    RISKS.map((risk) => [`${criticality}_${risk}`, DPC_ALERT_COLORS[index + 1]]),
  ),
]);

/** Color of each state of the precipitation of a day. */
export const PRECIPITATION_COLORS = Object.fromEntries(
  ["none", "light", "moderate", "heavy", "very_heavy"].map((amount, index) => [
    amount,
    DPC_PRECIPITATION_COLORS[index],
  ]),
);

/** Color of each state of the highest precipitation of a place: 1 to 5. */
export const HIGHEST_PRECIPITATION_COLORS = Object.fromEntries(
  DPC_PRECIPITATION_COLORS.map((color, index) => [String(index + 1), color]),
);

/**
 * Color of the number of phenomena near a place on a day: green without any,
 * as no alert; any other number keeps the color of the icons of the theme.
 */
export const NEARBY_PHENOMENA_COLORS = { 0: DPC_ALERT_COLORS[0] };

/** The sections of a place in a row: the place and two of its days. */
const ROW_SECTIONS = 3;

/**
 * The most columns of the view of a place: on a wide screen, the place, today
 * across two columns and tomorrow.
 */
const MAX_COLUMNS = 4;

/** The day that takes two columns of the view on a wide screen: its maps beside its tiles. */
const WIDE_DAY = "today";

/** The columns of the view the wide day takes. */
const WIDE_DAY_COLUMN_SPAN = 2;

/** The columns of the grid of a section, in each column of the view it takes. */
const SECTION_GRID_COLUMNS = 12;

/**
 * The shape of the map of the phenomena of a day across two columns of the
 * view: twice as wide as high, about the 4 rows (4 × 56 px + 3 × 8 px) the
 * map card takes in a section, on a column of the view of 450 to 500 px. In a
 * stack or a conditional card no grid gives it its height, and the map is
 * square without it.
 */
const PHENOMENA_MAP_ASPECT_RATIO = "2:1";

/**
 * The narrowest column of a sections view, and the room between its columns
 * and at its sides, in pixels: the defaults of Home Assistant
 * (`--ha-view-sections-column-min-width` and `--ha-view-sections-column-gap`).
 */
const SECTION_MIN_WIDTH = 320;
const SECTION_GAP = 32;

/**
 * The narrowest window in which the sections of a place stand in a row, in
 * pixels. Beside the sidebar of Home Assistant they may stand in two columns
 * instead, never in one.
 */
const ROW_MIN_WIDTH = ROW_SECTIONS * SECTION_MIN_WIDTH + (ROW_SECTIONS + 1) * SECTION_GAP;

/** The conditions of a window as wide as the row of the sections, and of a narrower one. */
const WIDE_WINDOW = { condition: "screen", media_query: `(width >= ${ROW_MIN_WIDTH}px)` };
const NARROW_WINDOW = { condition: "screen", media_query: `(width < ${ROW_MIN_WIDTH}px)` };

/**
 * The width of the sidebar of Home Assistant by its state, in pixels
 * (home-assistant-main.ts): open, collapsed to its icons, hidden.
 */
const SIDEBAR_WIDTHS = { docked: 256, auto: 56, always_hidden: 0 };

/** The diagnostic sensors of a place, by translation key. */
const BULLETIN_SENSORS = [
  "alert_zone",
  "vigilance_zone",
  "criticality_bulletin",
  "vigilance_bulletin",
  "criticality_valid_until",
  "vigilance_valid_until",
];

/**
 * The first versions of Home Assistant with the features the dashboard uses.
 * The alert card came in 2026.9, but its name, `alert_color` and `hide_state`
 * only in 2026.11: before, it shows the whole name of the entity, its state,
 * and the color of the `color` option.
 */
const ALERT_CARD_VERSION = [2026, 11];
const ENTITY_NAME_VERSION = [2025, 11];
/** States of an entity without data, such as the map of tomorrow after midnight. */
export const NO_DATA_STATES = ["unknown", "unavailable"];

/** The texts of the dashboard and of the editor of the cards, in the languages of the integration. */
// Keep each integration_name in sync with the top-level title in translations/*.json.
const TEXTS = {
  en: {
    integration_name: "Civil Protection Department",
    bulletins: "Bulletins",
    maps: "Maps",
    place: "Place",
    title: "Title",
    heading: "Heading",
    days: "Days",
    columns: "Columns",
    details: "Details",
    description:
      "Alerts and weather vigilance of the Civil Protection Department for your places in Italy.",
    no_places: "Add a place of the Civil Protection Department integration to see its alerts here.",
  },
  it: {
    integration_name: "Dipartimento Protezione Civile",
    bulletins: "Bollettini",
    maps: "Mappe",
    place: "Luogo",
    title: "Titolo",
    heading: "Intestazione",
    days: "Giorni",
    columns: "Colonne",
    details: "Dettagli",
    description:
      "Allerte e vigilanza meteo del Dipartimento della Protezione Civile per i tuoi luoghi in Italia.",
    no_places:
      "Aggiungi un luogo dell'integrazione Dipartimento Protezione Civile per vederne qui le allerte.",
  },
  "pt-BR": {
    integration_name: "Defesa Civil",
    bulletins: "Boletins",
    maps: "Mapas",
    place: "Lugar",
    title: "Título",
    heading: "Cabeçalho",
    days: "Dias",
    columns: "Colunas",
    details: "Detalhes",
    description:
      "Alertas e vigilância meteorológica da Defesa Civil para os seus lugares na Itália.",
    no_places: "Adicione um lugar da integração Defesa Civil para ver os alertas dele aqui.",
  },
  fr: {
    integration_name: "Département de la Protection civile",
    bulletins: "Bulletins",
    maps: "Cartes",
    place: "Lieu",
    title: "Titre",
    heading: "En-tête",
    days: "Jours",
    columns: "Colonnes",
    details: "Détails",
    description:
      "Alertes et vigilance météo du Département de la Protection civile pour vos lieux en Italie.",
    no_places:
      "Ajoutez un lieu de l'intégration Département de la Protection civile pour voir ses alertes ici.",
  },
  de: {
    integration_name: "Zivilschutzabteilung",
    bulletins: "Bulletins",
    maps: "Karten",
    place: "Ort",
    title: "Titel",
    heading: "Kopfzeile",
    days: "Tage",
    columns: "Spalten",
    details: "Details",
    description: "Warnungen und Wetterlage des Zivilschutzes für Ihre Orte in Italien.",
    no_places:
      "Fügen Sie einen Ort der Integration Zivilschutzabteilung hinzu, um hier seine Warnungen zu sehen.",
  },
  es: {
    integration_name: "Departamento de Protección Civil",
    bulletins: "Boletines",
    maps: "Mapas",
    place: "Lugar",
    title: "Título",
    heading: "Encabezado",
    days: "Días",
    columns: "Columnas",
    details: "Detalles",
    description:
      "Alertas y vigilancia meteorológica del Departamento de Protección Civil para tus lugares en Italia.",
    no_places:
      "Añade un lugar de la integración Departamento de Protección Civil para ver aquí sus alertas.",
  },
  "zh-Hans": {
    integration_name: "意大利民防部",
    bulletins: "公报",
    maps: "地图",
    place: "地点",
    title: "标题",
    heading: "标题栏",
    days: "日期",
    columns: "列数",
    details: "详情",
    description: "意大利民防部为您在意大利的地点提供的预警和气象警戒。",
    no_places: "添加意大利民防部集成的地点，即可在此查看其预警。",
  },
  ro: {
    integration_name: "Departamentul Protecției Civile",
    bulletins: "Buletine",
    maps: "Hărți",
    place: "Loc",
    title: "Titlu",
    heading: "Antet",
    days: "Zile",
    columns: "Coloane",
    details: "Detalii",
    description:
      "Alertele și vigilența meteorologică ale Departamentului Protecției Civile pentru locurile tale din Italia.",
    no_places:
      "Adaugă un loc al integrării Departamentul Protecției Civile pentru a-i vedea alertele aici.",
  },
  ar: {
    integration_name: "إدارة الحماية المدنية",
    bulletins: "النشرات",
    maps: "الخرائط",
    place: "المكان",
    title: "العنوان",
    heading: "الترويسة",
    days: "الأيام",
    columns: "الأعمدة",
    details: "التفاصيل",
    description: "إنذارات ويقظة الطقس من إدارة الحماية المدنية لأماكنك في إيطاليا.",
    no_places: "أضف مكاناً من تكامل إدارة الحماية المدنية لرؤية إنذاراته هنا.",
  },
  uk: {
    integration_name: "Департамент цивільного захисту",
    bulletins: "Бюлетені",
    maps: "Карти",
    place: "Місце",
    title: "Заголовок",
    heading: "Шапка",
    days: "Дні",
    columns: "Стовпці",
    details: "Подробиці",
    description:
      "Попередження та метеорологічна пильність Департаменту цивільного захисту для ваших місць в Італії.",
    no_places:
      "Додайте місце інтеграції «Департамент цивільного захисту», щоб побачити тут його попередження.",
  },
  sq: {
    integration_name: "Departamenti i Mbrojtjes Civile",
    bulletins: "Buletinet",
    maps: "Hartat",
    place: "Vendi",
    title: "Titulli",
    heading: "Koka",
    days: "Ditët",
    columns: "Kolonat",
    details: "Detajet",
    description:
      "Paralajmërimet dhe vigjilenca meteorologjike e Departamentit të Mbrojtjes Civile për vendet e tua në Itali.",
    no_places:
      "Shto një vend të integrimit Departamenti i Mbrojtjes Civile për të parë këtu paralajmërimet e tij.",
  },
  bn: {
    integration_name: "নাগরিক সুরক্ষা বিভাগ",
    bulletins: "বুলেটিন",
    maps: "মানচিত্র",
    place: "জায়গা",
    title: "শিরোনাম",
    heading: "হেডার",
    days: "দিন",
    columns: "কলাম",
    details: "বিস্তারিত",
    description:
      "ইতালিতে আপনার জায়গাগুলোর জন্য নাগরিক সুরক্ষা বিভাগের সতর্কতা ও আবহাওয়া নজরদারি।",
    no_places: "এখানে সতর্কতা দেখতে নাগরিক সুরক্ষা বিভাগ ইন্টিগ্রেশনের একটি জায়গা যোগ করুন।",
  },
  hi: {
    integration_name: "नागरिक सुरक्षा विभाग",
    bulletins: "बुलेटिन",
    maps: "मानचित्र",
    place: "स्थान",
    title: "शीर्षक",
    heading: "हेडर",
    days: "दिन",
    columns: "कॉलम",
    details: "विवरण",
    description: "इटली में आपके स्थानों के लिए नागरिक सुरक्षा विभाग की चेतावनियाँ और मौसम सतर्कता।",
    no_places:
      "यहाँ इसकी चेतावनियाँ देखने के लिए नागरिक सुरक्षा विभाग इंटीग्रेशन का एक स्थान जोड़ें।",
  },
};

/**
 * Return the texts in a language: its own, those of its base language
 * (`it` for `it-CH`, `pt-BR` for `pt`), or English.
 *
 * @param {string | undefined} language
 */
export function textsIn(language) {
  const base = (language ?? "en").split("-")[0];
  const match =
    Object.keys(TEXTS).find((known) => known === language) ??
    Object.keys(TEXTS).find((known) => known.split("-")[0] === base) ??
    "en";
  return TEXTS[/** @type {keyof typeof TEXTS} */ (match)];
}

/**
 * Return the localized dashboard creation suggestion.
 *
 * @param {string | undefined} language
 */
export function dashboardSuggestion(language) {
  return { title: textsIn(language).integration_name, icon: ICON };
}

/**
 * Return Home Assistant with the texts of the integration in the language of
 * the user. The frontend has the names of the entities; the names of the days
 * are those of the devices, which it loads when asked.
 *
 * @param {Hass} hass
 * @returns {Promise<Hass>}
 */
export async function withTexts(hass) {
  if (!hass.loadBackendTranslation) {
    return hass;
  }
  await hass.loadBackendTranslation("entity", PLATFORM);
  const localize = await hass.loadBackendTranslation("device", PLATFORM);
  return { ...hass, localize };
}

/**
 * Return a text of the integration in the language of the user, if the
 * frontend has it.
 *
 * @param {Hass} hass
 * @param {string} key e.g. "entity.sensor.precipitation.name"
 * @param {Record<string, string>} [values]
 */
export function translated(hass, key, values) {
  return hass.localize?.(`component.${PLATFORM}.${key}`, values) || undefined;
}

/**
 * Return the name of an entity of the integration in the language of the
 * user, from its translation key: "Precipitação" for the precipitation of a
 * day. Home Assistant names entities in the language of the server.
 *
 * @param {Hass} hass
 * @param {string} entity
 */
export function entityName(hass, entity) {
  const key = hass.entities[entity]?.translation_key;
  return key ? translated(hass, `entity.${entity.split(".")[0]}.${key}.name`) : undefined;
}

/**
 * Return the name of a day of a place in the language of the user: the name
 * the user gave its device, or the name of the days of the integration
 * ("Hoje"), or else the name of its device, in the language of the server.
 *
 * @param {Hass} hass
 * @param {Place} place
 * @param {string} day
 */
export function dayName(hass, place, day) {
  if (place.days.get(day)?.name_by_user) {
    return place.dayName(day);
  }
  const name = translated(hass, `device.${day}.name`, { place: place.name });
  if (!name) {
    return place.dayName(day);
  }
  const prefix = `${place.name} · `;
  return name.startsWith(prefix) ? name.slice(prefix.length) : name;
}

/**
 * Return whether Home Assistant is at least the given year and month version.
 *
 * @param {Hass} hass
 * @param {number[]} version e.g. [2026, 9]
 */
export function isAtLeast(hass, [year, month]) {
  const [major, minor] = hass.config.version.split(".").map(Number);
  return major > year || (major === year && minor >= month);
}

/** A DPC place: its device and its entities, by domain, translation key and day. */
export class Place {
  /**
   * @param {DeviceEntry} device
   * @param {PlaceEntity[]} entities
   * @param {Map<string, DeviceEntry>} [days] The device of each day, by day.
   */
  constructor(device, entities, days = new Map()) {
    this.device = device;
    this.entries = entities;
    this.days = days;
  }

  /** The name of the place, as the user sees its device. */
  get name() {
    return this.device.name_by_user || this.device.name || "DPC";
  }

  /**
   * Return the entity ID of an entity of the place or of a day, if it is enabled.
   *
   * @param {string} domain e.g. "sensor"
   * @param {string} translationKey e.g. "alert"
   * @param {string | null} [day] e.g. "today"; none for an entity of the place
   */
  entity(domain, translationKey, day = null) {
    return this.entries.find(
      ({ entry, day: dayOfEntry }) =>
        entry.entity_id.startsWith(`${domain}.`) &&
        entry.translation_key === translationKey &&
        dayOfEntry === day,
    )?.entry.entity_id;
  }

  /**
   * Return the entity IDs of all the entities of a domain on a day, e.g. the phenomena.
   *
   * @param {string} domain
   * @param {string} day
   */
  entitiesOf(domain, day) {
    return this.entries
      .filter(
        ({ entry, day: dayOfEntry }) =>
          entry.entity_id.startsWith(`${domain}.`) && dayOfEntry === day,
      )
      .map(({ entry }) => entry.entity_id)
      .sort();
  }

  /**
   * Return the name of a day of the place, as its device says it: "Hoje" for
   * "Milano · Hoje", or the name the user gave the device.
   *
   * @param {string} day
   */
  dayName(day) {
    const device = this.days.get(day);
    const name = device?.name_by_user || device?.name || day;
    const prefix = `${this.name} · `;
    return name.startsWith(prefix) ? name.slice(prefix.length) : name;
  }
}

/**
 * Return the day of the device of a day, from its identifier; null for a place.
 *
 * @param {DeviceEntry} device
 */
export function dayOf(device) {
  for (const [domain, id] of device.identifiers ?? []) {
    const day = DAYS.find((candidate) => String(id).endsWith(`-${candidate}`));
    if (domain === PLATFORM && day) {
      return day;
    }
  }
  return null;
}

/**
 * Return the DPC places, from the devices of the visible DPC entities.
 *
 * @param {Hass} hass
 * @returns {Place[]}
 */
export function findPlaces(hass) {
  /** @type {Map<string, PlaceEntity[]>} */
  const entitiesByPlace = new Map();
  /** @type {Map<string, Map<string, DeviceEntry>>} */
  const daysByPlace = new Map();
  for (const entry of Object.values(hass.entities)) {
    const device = entry.device_id ? hass.devices[entry.device_id] : undefined;
    if (entry.platform !== PLATFORM || !device || entry.hidden) {
      continue;
    }
    // The entities of a day belong to the place of its device
    const day = dayOf(device);
    const placeId = (day && device.via_device_id) || device.id;
    const entities = entitiesByPlace.get(placeId) ?? [];
    entities.push({ entry, day });
    entitiesByPlace.set(placeId, entities);
    if (day) {
      const days = daysByPlace.get(placeId) ?? new Map();
      days.set(day, device);
      daysByPlace.set(placeId, days);
    }
  }
  return [...entitiesByPlace]
    .filter(([placeId]) => hass.devices[placeId])
    .map(
      ([placeId, entities]) => new Place(hass.devices[placeId], entities, daysByPlace.get(placeId)),
    )
    .sort((a, b) => a.name.localeCompare(b.name));
}

/**
 * Return a URL path made of a name: "Città di Castello" is "citta-di-castello".
 *
 * @param {string} name
 */
export function slugify(name) {
  return (
    name
      .normalize("NFD")
      .replace(/[̀-ͯ]/g, "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-")
      .replace(/^-|-$/g, "") || "dpc"
  );
}

/**
 * Return the variants of a card, one per state, each in the color of its
 * state and visible only in that state; and the card without color for any
 * other state. Without data (unknown, unavailable), the card is hidden.
 *
 * Cards have a fixed color: the variants give them the color of the state.
 *
 * @param {Card} card
 * @param {string} entity
 * @param {Record<string, string>} colors The color of each state.
 * @param {string} colorOption The option of the card that sets its color.
 * @returns {Card[]}
 */
export function colorByState(card, entity, colors, colorOption = "color") {
  const states = Object.keys(colors);
  return [
    ...states.map((state) => ({
      ...card,
      [colorOption]: colors[state],
      visibility: [{ condition: "state", entity, state }],
    })),
    {
      ...card,
      visibility: [{ condition: "state", entity, state_not: [...states, ...NO_DATA_STATES] }],
    },
  ];
}

/**
 * Return the condition that shows a card while its entity has data: not
 * unknown nor unavailable, as tomorrow after midnight, until the next bulletin.
 *
 * @param {string} entity
 */
export function withData(entity) {
  return { condition: "state", entity, state_not: NO_DATA_STATES };
}

/**
 * Return the banners of a risk, shown while it is on, in the color of its level.
 *
 * An alert card, or a tile before Home Assistant has the options of the alert
 * card, in the color of the level, with the name of the risk alone. Without
 * the level of the risk, as when the place shows no sensors, the risk is all
 * the dashboard has of it: its tile, shown whether it is on or off, while it
 * has data, as the levels are.
 *
 * @param {Hass} hass
 * @param {string} entity A binary sensor of a risk.
 * @param {string} [level] The sensor of the level of the same risk and day.
 * @returns {Card[]}
 */
export function riskBanners(hass, entity, level) {
  if (!level) {
    return [
      { ...tile(hass, entity, { grid_options: { columns: 4 } }), visibility: [withData(entity)] },
    ];
  }
  const isOn = { condition: "state", entity, state: "on" };
  const hasAlertCard = isAtLeast(hass, ALERT_CARD_VERSION);
  return Object.entries(ALERT_COLORS).map(([state, color]) => ({
    ...(hasAlertCard
      ? {
          type: "alert",
          entity,
          name: entityName(hass, entity) ?? { type: "entity" },
          alert_color: color,
        }
      : { ...tile(hass, entity), color }),
    hide_state: true,
    visibility: [isOn, { condition: "state", entity: level, state }],
  }));
}

/**
 * Return a tile of an entity, named in the language of the user, or else
 * without the place when Home Assistant can.
 *
 * @param {Hass} hass
 * @param {string} entity
 * @param {Card} [options]
 * @returns {Card}
 */
export function tile(hass, entity, options = {}) {
  const translatedName = entityName(hass, entity);
  /** @type {Card} */
  let name = {};
  if (translatedName) {
    name = { name: translatedName };
  } else if (isAtLeast(hass, ENTITY_NAME_VERSION)) {
    name = { name: { type: "entity" } };
  }
  return { type: "tile", entity, ...name, ...options };
}

/**
 * Return the picture of a map of a day: the preview of DPC named in the
 * language of the user, what the integration draws (a map, a legend) without
 * a name, which would cover the legend. Whole, as tall as the cards beside it
 * may make it: the card shows its paper around it, of the color of the map.
 *
 * @param {Hass} hass
 * @param {DayMap} map
 * @returns {Card}
 */
function mapPicture(hass, { entity, drawn }) {
  const name = drawn ? undefined : entityName(hass, entity);
  return {
    type: "picture-entity",
    entity,
    ...(name ? { name } : {}),
    ...(drawn ? { show_name: false } : {}),
    show_state: false,
    fit_mode: "contain",
    grid_options: { columns: 6 },
    visibility: [withData(entity)],
  };
}

/**
 * Return the condition that is met while exactly one of the maps has data.
 *
 * @param {string[]} maps One or two image entities.
 */
function oneMapShown(maps) {
  return {
    condition: "or",
    conditions: maps.map((map) => ({
      condition: "and",
      conditions: maps.map((other) => (other === map ? withData(other) : withoutData(other))),
    })),
  };
}

/**
 * Return the condition that is met while none or all of the maps have data.
 *
 * @param {string[]} maps One or two image entities.
 */
function notOneMapShown(maps) {
  return {
    condition: "or",
    conditions: [
      ...(maps.length > 1 ? [{ condition: "and", conditions: maps.map(withData) }] : []),
      { condition: "and", conditions: maps.map(withoutData) },
    ],
  };
}

/**
 * Return the condition that is met while an entity has no data: unknown or unavailable.
 *
 * @param {string} entity
 */
function withoutData(entity) {
  return { condition: "state", entity, state: NO_DATA_STATES };
}

/**
 * Return the cards that follow the maps of a day stacked, shown beside the
 * map while only one map shows; none without maps.
 *
 * A map is as tall as its picture, so it takes a single row of the section,
 * as tall as the map: a card beside it would take the rest of that row and
 * leave the others below the map. Stacked, they all go beside it.
 *
 * @param {string[]} maps The image entities of the maps of the day.
 * @param {Card[]} cards
 * @returns {Card[]}
 */
function stackedBesideOneMap(maps, cards) {
  if (!maps.length || !cards.length) {
    return [];
  }
  return [
    {
      type: "vertical-stack",
      cards: cards.map(({ grid_options, ...card }) => card),
      grid_options: { columns: 6 },
      visibility: [oneMapShown(maps)],
    },
  ];
}

/**
 * Return the cards that follow the maps of a day, shown in the grid of the
 * section unless they are stacked beside the only map shown.
 *
 * @param {string[]} maps The image entities of the maps of the day.
 * @param {Card[]} cards
 * @returns {Card[]}
 */
function inGridUnlessOneMap(maps, cards) {
  if (!maps.length) {
    return cards;
  }
  return cards.map((card) => ({
    ...card,
    visibility: [...(card.visibility ?? []), notOneMapShown(maps)],
  }));
}

/**
 * Return the tile of an entity in the color of its state; none without the entity.
 *
 * @param {Hass} hass
 * @param {string | undefined} entity
 * @param {Record<string, string>} colors
 * @param {Card} [options]
 * @returns {Card[]}
 */
function coloredTile(hass, entity, colors, options = {}) {
  return entity ? colorByState(tile(hass, entity, options), entity, colors) : [];
}

/**
 * Return the tiles of entities, those that are enabled, shown while they have data.
 *
 * @param {Hass} hass
 * @param {Array<string | undefined>} entities
 * @param {Card} [options]
 * @returns {Card[]}
 */
function tiles(hass, entities, options = {}) {
  return entities.flatMap((entity) =>
    entity ? [{ ...tile(hass, entity, options), visibility: [withData(entity)] }] : [],
  );
}

/**
 * Return the section of the whole place: its highest alert and precipitation,
 * in the colors of DPC, then its zones, when each bulletin was published, and
 * until when each covers.
 *
 * @param {Hass} hass
 * @param {Place} place
 * @returns {Section}
 */
export function placeSection(hass, place) {
  const half = { grid_options: { columns: 6 } };
  return {
    type: "grid",
    cards: [
      { type: "heading", heading: place.name, icon: ICON },
      ...coloredTile(hass, place.entity("sensor", "highest_alert"), HIGHEST_ALERT_COLORS, half),
      ...coloredTile(
        hass,
        place.entity("sensor", "highest_precipitation"),
        HIGHEST_PRECIPITATION_COLORS,
        half,
      ),
      ...tiles(
        hass,
        BULLETIN_SENSORS.map((key) => place.entity("sensor", key)),
        half,
      ),
    ],
  };
}

/**
 * @typedef {object} BulletinMaps The pictures of a bulletin on a day.
 * @property {Card} [map] Its map.
 * @property {Card} [legend] The legend of its drawn map, when it is an entity.
 *
 * @typedef {object} DayCards The cards of a day, before a section lays them out.
 * @property {Card} heading The name of the day.
 * @property {Card[]} banners A banner for each risk on, in the color of its level.
 * @property {Card[]} riskTiles A tile of each risk without its level, on or off.
 * @property {Card[]} summary The alert and the criticality, as wide as the section.
 * @property {BulletinMaps[]} bulletins The maps of the bulletins, and their legends.
 * @property {Card | undefined} phenomena The map of the phenomena near the place.
 * @property {Card[]} tiles The level of each risk, the precipitation and the
 *   number of phenomena.
 */

/**
 * Return the cards of a day: the banners of its risks, its alert and
 * criticality, the maps of its bulletins, the phenomena near the place on a
 * map, then the level of each risk, the precipitation and the number of
 * phenomena.
 *
 * @param {Hass} hass
 * @param {Place} place
 * @param {string} day e.g. "today"
 * @returns {DayCards}
 */
function dayCards(hass, place, day) {
  /** @param {string} domain @param {string} key */
  const entity = (domain, key) => place.entity(domain, key, day);
  const risks = RISK_SENSORS.flatMap((key) => {
    const risk = entity("binary_sensor", key);
    return risk ? [{ risk, level: entity("sensor", `${key}_level`) }] : [];
  });
  const phenomena = place.entitiesOf("geo_location", day);
  return {
    heading: { type: "heading", heading: dayName(hass, place, day), icon: "mdi:calendar" },
    banners: risks.flatMap(({ risk, level }) => (level ? riskBanners(hass, risk, level) : [])),
    riskTiles: risks.flatMap(({ risk, level }) => (level ? [] : riskBanners(hass, risk))),
    summary: [
      ...coloredTile(hass, entity("sensor", "alert"), ALERT_COLORS, {
        state_content: ["state", "risks"],
        grid_options: { columns: 12 },
      }),
      ...coloredTile(hass, entity("sensor", "criticality"), CRITICALITY_COLORS, {
        grid_options: { columns: 12 },
      }),
    ],
    bulletins: ["criticality", "vigilance"].flatMap((kind) => {
      // The day after tomorrow has a vigilance map only when it is drawn
      const drawn = entity("image", `${kind}_drawn_map`);
      const preview = entity("image", `${kind}_map`);
      const legend = entity("image", `${kind}_legend`);
      /** @type {DayMap | undefined} */
      let map;
      if (drawn) {
        map = { entity: drawn, drawn: true };
      } else if (preview) {
        map = { entity: preview, drawn: false };
      }
      /** @type {BulletinMaps} */
      const pictures = {
        ...(map ? { map: mapPicture(hass, map) } : {}),
        // Drawn too, below its map
        ...(legend ? { legend: mapPicture(hass, { entity: legend, drawn: true }) } : {}),
      };
      return pictures.map || pictures.legend ? [pictures] : [];
    }),
    phenomena: phenomena.length
      ? {
          type: "map",
          // The icon of the kind of phenomenon, rather than the initials of its name
          entities: phenomena.map((phenomenon) => ({ entity: phenomenon, label_mode: "icon" })),
          grid_options: { columns: 12 },
        }
      : undefined,
    tiles: [
      ...RISK_SENSORS.flatMap((key) =>
        coloredTile(hass, entity("sensor", `${key}_level`), ALERT_COLORS, {
          grid_options: { columns: 4 },
        }),
      ),
      ...coloredTile(hass, entity("sensor", "precipitation"), PRECIPITATION_COLORS, {
        grid_options: { columns: 6 },
      }),
      ...coloredTile(hass, entity("sensor", "nearby_phenomena"), NEARBY_PHENOMENA_COLORS, {
        grid_options: { columns: 6 },
      }),
    ],
  };
}

/**
 * Return the section of a day, in one column of the view: a banner for each
 * risk on, the alert and the criticality, the maps of the bulletins and the
 * phenomena near the place on a map, then the level of each risk, the
 * precipitation and the number of phenomena.
 *
 * The maps come right after cards as wide as the section, so that the two maps
 * of the bulletins start a row together, rather than one of them filling the
 * room a smaller card left. While only one map shows, the cards that follow
 * the maps are stacked beside it.
 *
 * @param {Hass} hass
 * @param {Place} place
 * @param {string} day e.g. "today"
 * @returns {Section}
 */
export function daySection(hass, place, day) {
  const { heading, banners, riskTiles, summary, bulletins, phenomena, tiles } = dayCards(
    hass,
    place,
    day,
  );
  const maps = bulletins.flatMap(({ map }) => (map ? [map] : []));
  const mapEntities = maps.map((map) => map.entity);
  return {
    type: "grid",
    cards: [
      heading,
      ...banners,
      ...riskTiles,
      ...summary,
      ...maps,
      ...stackedBesideOneMap(mapEntities, tiles),
      ...bulletins.flatMap(({ legend }) => (legend ? [legend] : [])),
      ...(phenomena ? [phenomena] : []),
      ...inGridUnlessOneMap(mapEntities, tiles),
    ],
  };
}

/**
 * Return a card without its size in a section, as in a stack or a grid card,
 * which give it theirs.
 *
 * @param {Card} card
 * @returns {Card}
 */
function unsized({ grid_options, ...card }) {
  return card;
}

/**
 * Return a card that Home Assistant builds only while the conditions of a
 * screen hold, in a conditional card. Hidden by its visibility, or by that of
 * its section, a card is built all the same: a map would draw its map.
 *
 * @param {Card[]} screen
 * @param {Card} card
 * @returns {Card}
 */
function builtOnlyOn(screen, card) {
  return { type: "conditional", conditions: screen, card };
}

/**
 * Return the section of a day across two columns of the view: its name, then
 * in the first column its banners, alert and criticality, and its tiles two by
 * two; in the second, the maps of its bulletins side by side, each above its
 * legend, and the map of the phenomena. None without maps, which would leave
 * the second column empty.
 *
 * In a stack the cards take its width, one below the other: in a grid card,
 * the tiles stand two by two, as in a column of the view. A map of a bulletin
 * without data is hidden, and the other takes the whole column.
 *
 * @param {Hass} hass
 * @param {Place} place
 * @param {string} day e.g. "today"
 * @param {Card[]} screen The conditions of the screens that show it: the map
 *   of the phenomena is built only on them.
 * @returns {Section | undefined}
 */
export function wideDaySection(hass, place, day, screen) {
  const { heading, banners, riskTiles, summary, bulletins, phenomena, tiles } = dayCards(
    hass,
    place,
    day,
  );
  if (!bulletins.length && !phenomena) {
    return undefined;
  }
  const twoByTwo = [...riskTiles, ...tiles].map(unsized);
  const column = { columns: SECTION_GRID_COLUMNS };
  return {
    type: "grid",
    column_span: WIDE_DAY_COLUMN_SPAN,
    cards: [
      heading,
      {
        type: "vertical-stack",
        cards: [
          ...[...banners, ...summary].map(unsized),
          ...(twoByTwo.length
            ? [{ type: "grid", columns: 2, square: false, cards: twoByTwo }]
            : []),
        ],
        grid_options: column,
      },
      {
        type: "vertical-stack",
        cards: [
          ...(bulletins.length
            ? [
                {
                  type: "horizontal-stack",
                  cards: bulletins.map(({ map, legend }) => {
                    const pictures = [map, legend].flatMap((card) => (card ? [unsized(card)] : []));
                    return {
                      type: "vertical-stack",
                      cards: pictures,
                      // Hidden whole, so that the map beside it takes the column
                      visibility: [
                        {
                          condition: "or",
                          conditions: pictures.map(({ entity }) => withData(entity)),
                        },
                      ],
                    };
                  }),
                },
              ]
            : []),
          ...(phenomena
            ? [
                builtOnlyOn(screen, {
                  ...unsized(phenomena),
                  aspect_ratio: PHENOMENA_MAP_ASPECT_RATIO,
                }),
              ]
            : []),
        ],
        grid_options: column,
      },
    ],
  };
}

/**
 * Return a section shown while any of its entities has data, as its cards are.
 *
 * Without data, as the day after tomorrow from midnight until the next
 * bulletin, every card of a section is hidden: so is the section, rather than
 * its heading alone. Sections have visibility conditions since Home Assistant
 * 2024.6.
 *
 * @param {Section} section
 * @returns {Section}
 */
export function shownWithData(section) {
  const entities = [
    ...new Set(
      section.cards.flatMap((card) => [
        card.entity,
        ...(card.entities ?? []).map((/** @type {Card} */ item) => item.entity),
      ]),
    ),
  ].filter((entity) => entity !== undefined);
  if (!entities.length) {
    return section;
  }
  return { ...section, visibility: [{ condition: "or", conditions: entities.map(withData) }] };
}

/**
 * Return the sections of a place, with its last day below the place when they
 * do not fit in a row.
 *
 * The last day, the day after tomorrow, has at most a single map, the
 * vigilance map drawn: in its own section, it would stand alone in a second
 * row, below the tallest of the other days. In a
 * wide window it follows the place, in its section; in a narrower one, where
 * the sections may stand in a single column, it keeps its own section, after
 * the other days.
 *
 * @param {Section[]} sections The section of the place, then those of its days,
 *   each shown while it has data.
 * @returns {Section[]}
 */
export function lastDayBelowPlace(sections) {
  if (sections.length <= ROW_SECTIONS) {
    return sections;
  }
  const [placeOnly, ...days] = sections;
  const lastDay = /** @type {Section} */ (days.pop());
  const [heading, ...cards] = lastDay.cards;
  /** @param {Card} card @param {Card[]} conditions */
  const inWideWindow = (card, conditions = []) => ({
    ...card,
    visibility: [...conditions, ...(card.visibility ?? []), WIDE_WINDOW],
  });
  return [
    shownWithData({
      ...placeOnly,
      cards: [
        ...placeOnly.cards,
        // The heading, as the section of the day, only while the day has data
        inWideWindow(heading, lastDay.visibility),
        ...cards.map((card) => inWideWindow(card)),
      ],
    }),
    ...days,
    { ...lastDay, visibility: [...(lastDay.visibility ?? []), NARROW_WINDOW] },
  ];
}

/**
 * Return the width of the sidebar of the user, as the view is generated: none
 * in kiosk mode. Below 871 px the sidebar is a drawer, but so narrow a window
 * has fewer columns than the wide screen asks.
 *
 * @param {Hass} hass
 */
function sidebarWidth(hass) {
  if (hass.kioskMode) {
    return 0;
  }
  return SIDEBAR_WIDTHS[hass.dockedSidebar ?? "docked"] ?? SIDEBAR_WIDTHS.docked;
}

/**
 * Return the conditions of the screens on which the view has all its columns,
 * and of the others, as Home Assistant counts them: the width of the view,
 * without the sidebar, less its sides, plus a gap, by the narrowest column
 * plus a gap. From 1696 px with the sidebar open, 1496 px collapsed.
 *
 * @param {Hass} hass
 */
export function wideScreen(hass) {
  const width = MAX_COLUMNS * (SECTION_MIN_WIDTH + SECTION_GAP) + SECTION_GAP + sidebarWidth(hass);
  return {
    on: [{ condition: "screen", media_query: `(width >= ${width}px)` }],
    off: [{ condition: "screen", media_query: `(width < ${width}px)` }],
  };
}

/**
 * Return the sections of a day across two columns of the view on a wide
 * screen, and in one on the others, as Home Assistant shows the condition of
 * each as the screen changes; its section alone without maps.
 *
 * Only the section across two columns builds its map of the phenomena on its
 * screens alone: it is hidden below them, on most screens. In one column, the
 * map keeps the height of its rows in the section, which a conditional card
 * would not give it, and is built hidden on a wide screen.
 *
 * @param {Hass} hass
 * @param {Place} place
 * @param {string} day e.g. "today"
 * @param {Section} section The section of the day in one column, shown while it has data.
 * @returns {Section[]}
 */
export function acrossTwoColumns(hass, place, day, section) {
  const { on, off } = wideScreen(hass);
  const wide = wideDaySection(hass, place, day, on);
  if (!wide) {
    return [section];
  }
  const shownWhile = section.visibility ?? [];
  return [
    { ...wide, visibility: [...shownWhile, ...on] },
    { ...section, visibility: [...shownWhile, ...off] },
  ];
}

/**
 * Return the view of a place: the sections of the place and of its days that
 * have more than their heading, as when the place shows no sensors, each shown
 * while it has data; today across two columns on a wide screen.
 *
 * @param {Hass} hass
 * @param {Place} place
 */
export function placeView(hass, place) {
  const days = DAYS.filter((day) => place.days.has(day));
  const sections = [
    placeSection(hass, place),
    ...days.map((day) => daySection(hass, place, day)),
  ].map(shownWithData);
  const wideDay = days[0] === WIDE_DAY ? sections[1] : undefined;
  return {
    type: "sections",
    max_columns: MAX_COLUMNS,
    sections: lastDayBelowPlace(sections.filter((section) => section.cards.length > 1)).flatMap(
      (section) =>
        section === wideDay ? acrossTwoColumns(hass, place, WIDE_DAY, section) : [section],
    ),
  };
}

/**
 * Return the dashboard: a view per place, each built by the view strategy.
 *
 * @param {Hass} hass
 */
export function generateDashboard(hass) {
  const places = findPlaces(hass);
  if (!places.length) {
    const texts = textsIn(hass.locale?.language ?? hass.language);
    return {
      views: [
        {
          type: "panel",
          cards: [{ type: "markdown", content: texts.no_places }],
        },
      ],
    };
  }
  /** @type {Set<string>} */
  const paths = new Set();
  return {
    views: places.map((place) => {
      let path = slugify(place.name);
      for (let number = 2; paths.has(path); number += 1) {
        path = `${slugify(place.name)}-${number}`;
      }
      paths.add(path);
      // No icon: a tab with an icon shows only the icon, and every place has the same
      return {
        title: place.name,
        path,
        strategy: { type: `custom:${STRATEGY}`, device_id: place.device.id },
      };
    }),
  };
}

/**
 * Return the view of the place of a device, for `custom:dpc-alert` in a view.
 *
 * @param {{ device_id?: string }} config
 * @param {Hass} hass
 */
export function generateView(config, hass) {
  const place = findPlaces(hass).find((candidate) => candidate.device.id === config.device_id);
  if (!place) {
    const texts = textsIn(hass.locale?.language ?? hass.language);
    return { type: "panel", cards: [{ type: "markdown", content: texts.no_places }] };
  }
  return placeView(hass, place);
}

// The strategies, as Home Assistant looks them up: a custom element per kind,
// with static methods. Not defined outside a browser, as in the tests.

/** Rebuild the dashboard when DPC entities or places come and go. */
const REGISTRY_DEPENDENCIES = ["entities", "devices"];

if (globalThis.customElements && globalThis.HTMLElement) {
  class DpcDashboardStrategy extends HTMLElement {
    static registryDependencies = REGISTRY_DEPENDENCIES;

    static noEditor = true;

    /** @param {unknown} _config @param {Hass} hass */
    static async generate(_config, hass) {
      return generateDashboard(hass);
    }

    /** @param {Hass} hass */
    static getCreateSuggestions(hass) {
      return dashboardSuggestion(hass.locale?.language ?? hass.language);
    }
  }

  class DpcViewStrategy extends HTMLElement {
    static registryDependencies = REGISTRY_DEPENDENCIES;

    /** @param {{ device_id?: string }} config @param {Hass} hass */
    static async generate(config, hass) {
      return generateView(config, await withTexts(hass));
    }
  }

  /** @param {string} tag @param {CustomElementConstructor} strategy */
  const define = (tag, strategy) => customElements.get(tag) || customElements.define(tag, strategy);
  define(`ll-strategy-dashboard-${STRATEGY}`, DpcDashboardStrategy);
  define(`ll-strategy-view-${STRATEGY}`, DpcViewStrategy);

  // Listed under Community dashboards in the Add dashboard dialog
  const strategies = /** @type {any} */ (window).customStrategies ?? [];
  /** @type {any} */ (window).customStrategies = strategies;
  if (!strategies.some((/** @type {{ type: string }} */ item) => item.type === STRATEGY)) {
    strategies.push({
      type: STRATEGY,
      strategyType: "dashboard",
      name: "DPC Alert",
      description: textsIn(document.documentElement.lang || navigator.language).description,
      documentationURL:
        "https://github.com/caiosweet/Home-Assistant-custom-components-DPC-Alert#dashboard",
    });
  }
}
