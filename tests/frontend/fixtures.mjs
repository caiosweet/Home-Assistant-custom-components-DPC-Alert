// Fixtures of the tests of the frontend: DPC places as Home Assistant has them.

/** The days of a place: how entity IDs and device names say them. */
export const DAYS = {
  today: { id: "today", name: "Today" },
  tomorrow: { id: "tomorrow", name: "Tomorrow" },
  aftertomorrow: { id: "after_tomorrow", name: "Day after tomorrow" },
};

/** Return the devices of a DPC place: the place, and its days linked to it. */
export function placeDevices(id, name) {
  return Object.fromEntries([
    [id, { id, name, identifiers: [["dpc", 41.9, 12.5]] }],
    ...Object.entries(DAYS).map(([day, { name: dayName }]) => [
      `${id}-${day}`,
      {
        id: `${id}-${day}`,
        name: `${name} · ${dayName}`,
        identifiers: [["dpc", `41.900000_12.500000-${day}`]],
        via_device_id: id,
      },
    ]),
  ]);
}

/**
 * Return the registry entries of the entities of a DPC place and of its days,
 * with the previews of DPC, or the maps the integration draws for each day and
 * their legends.
 */
export function placeEntities(device, prefix, phenomena = [], { drawn = false } = {}) {
  const entity = (domain, key, day = null, translationKey = key) => ({
    entity_id: day ? `${domain}.${prefix}_${DAYS[day].id}_${key}` : `${domain}.${prefix}_${key}`,
    platform: "dpc",
    device_id: day ? `${device}-${day}` : device,
    translation_key: translationKey,
  });
  // A drawn map has the entity ID of the preview, and a translation key of its own
  const map = (kind, day) =>
    drawn
      ? entity("image", `${kind}_map`, day, `${kind}_drawn_map`)
      : entity("image", `${kind}_map`, day);
  return [
    ...[
      "highest_alert",
      "highest_precipitation",
      "alert_zone",
      "vigilance_zone",
      "criticality_bulletin",
      "vigilance_bulletin",
      "criticality_valid_until",
      "vigilance_valid_until",
    ].map((key) => entity("sensor", key)),
    ...["today", "tomorrow"].flatMap((day) => [
      entity("sensor", "alert", day),
      entity("sensor", "criticality", day),
      ...["hydraulic_risk", "thunderstorm_risk", "hydrogeological_risk"].flatMap((key) => [
        entity("binary_sensor", key, day),
        entity("sensor", `${key}_level`, day),
      ]),
      map("criticality", day),
      ...(drawn ? [entity("image", "criticality_legend", day)] : []),
      ...(drawn ? [] : [map("vigilance", day)]),
    ]),
    ...Object.keys(DAYS).flatMap((day) => [
      entity("sensor", "precipitation", day),
      entity("sensor", "nearby_phenomena", day),
      ...(drawn ? [map("vigilance", day), entity("image", "vigilance_legend", day)] : []),
    ]),
    ...phenomena.map(([category, day]) => entity("geo_location", category, day)),
  ];
}

/**
 * Return a Home Assistant with the places Roma (with 2 phenomena, its maps
 * drawn with their legends) and Milano (with the previews of DPC).
 */
export function homeAssistant({
  version = "2026.11.0",
  language = "en",
  serverLanguage = "en",
  entities = [],
} = {}) {
  const all = [
    ...placeEntities(
      "roma",
      "dpc_roma",
      [
        ["isolated_thunderstorms_sse", "today"],
        ["moderate_sea_sw", "tomorrow"],
      ],
      { drawn: true },
    ),
    ...placeEntities("milano", "dpc_milano"),
    // Another integration on the same device is not shown
    { entity_id: "sensor.other", platform: "other", device_id: "roma" },
    ...entities,
  ];
  const milano = placeDevices("milano", "Milano");
  milano.milano.name_by_user = null;
  return {
    config: { version, language: serverLanguage },
    locale: { language },
    devices: { ...placeDevices("roma", "Roma"), ...milano },
    entities: Object.fromEntries(all.map((entry) => [entry.entity_id, entry])),
  };
}
