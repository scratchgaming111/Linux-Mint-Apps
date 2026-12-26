// Curated Biblical Atlas Metadata: Eras, Tribes, Journeys, Books & 3D Structures

export const CATEGORY_META = {
  settlement: { label: "Settlements", color: "#7dcfff", radius: 4.5 },
  structure:  { label: "Structures & Gates", color: "#fbbf24", radius: 5.5 },
  region:     { label: "Regions & Lands", color: "#bb9af7", radius: 5.0 },
  water:      { label: "Rivers & Seas", color: "#38bdf8", radius: 4.5 },
  mountain:   { label: "Mountains & Hills", color: "#f97316", radius: 5.0 },
  campsite:   { label: "Exodus Camps", color: "#4ade80", radius: 4.5 },
  natural:    { label: "Valleys & Gardens", color: "#a3e635", radius: 4.0 },
  people:     { label: "People Groups", color: "#fb7185", radius: 4.5 },
  road:       { label: "Ancient Roads", color: "#cbd5e1", radius: 4.0 },
  other:      { label: "Other", color: "#94a3b8", radius: 4.0 },
};

export const BOOK_NAMES = {
  Gen: "Genesis", Exod: "Exodus", Lev: "Leviticus", Num: "Numbers", Deut: "Deuteronomy",
  Josh: "Joshua", Judg: "Judges", Ruth: "Ruth", "1Sam": "1 Samuel", "2Sam": "2 Samuel",
  "1Kgs": "1 Kings", "2Kgs": "2 Kings", "1Chr": "1 Chronicles", "2Chr": "2 Chronicles",
  Ezra: "Ezra", Neh: "Nehemiah", Esth: "Esther", Job: "Job", Ps: "Psalms", Prov: "Proverbs",
  Eccl: "Ecclesiastes", Song: "Song of Solomon", Isa: "Isaiah", Jer: "Jeremiah",
  Lam: "Lamentations", Ezek: "Ezekiel", Dan: "Daniel", Hos: "Hosea", Joel: "Joel",
  Amos: "Amos", Obad: "Obadiah", Jonah: "Jonah", Mic: "Micah", Nah: "Nahum", Hab: "Habakkuk",
  Zeph: "Zephaniah", Hag: "Haggai", Zech: "Zechariah", Mal: "Malachi",
  Matt: "Matthew", Mark: "Mark", Luke: "Luke", John: "John", Acts: "Acts",
  Rom: "Romans", "1Cor": "1 Corinthians", "2Cor": "2 Corinthians", Gal: "Galatians",
  Eph: "Ephesians", Phil: "Philippians", Col: "Colossians", "1Thess": "1 Thessalonians",
  "2Thess": "2 Thessalonians", "1Tim": "1 Timothy", "2Tim": "2 Timothy", Titus: "Titus",
  Phlm: "Philemon", Heb: "Hebrews", Jas: "James", "1Pet": "1 Peter", "2Pet": "2 Peter",
  "1John": "1 John", "2John": "2 John", "3John": "3 John", Jude: "Jude", Rev: "Revelation",
};

export const ERAS = [
  { id: "none",         short: "Modern",   title: "All Biblical Locations (No Empire Overlay)", date: "All Eras", file: null, desc: "Displaying all 1,335 geocoded biblical places without historical border overlays." },
  { id: "bc2000",       short: "2000 BC",  title: "Age of the Patriarchs", date: "c. 2000 BC", file: "data/eras/world_bc2000.geojson", desc: "Abraham called from Ur & Haran; Middle Kingdom Egypt; Amorite kingdoms in Canaan & Mesopotamia." },
  { id: "bc1500",       short: "1500 BC",  title: "Egypt & Late Bronze Age", date: "c. 1500 BC", file: "data/eras/world_bc1500.geojson", desc: "New Kingdom Egypt dominates Canaan; Hittites in Anatolia; Israel's bondage and Exodus horizon." },
  { id: "bc1000",       short: "1000 BC",  title: "United Monarchy", date: "c. 1000 BC", file: "data/eras/world_bc1000.geojson", desc: "Kingdoms of David & Solomon centered in Jerusalem; Phoenicia, Aram-Damascus, Philistia, Egypt." },
  { id: "bc700",        short: "700 BC",   title: "Assyrian Empire & Divided Kingdoms", date: "c. 700 BC", file: "data/eras/world_bc700.geojson", desc: "Neo-Assyrian Empire conquers Northern Israel (722 BC); Judah survives under Hezekiah & Isaiah." },
  { id: "bc500",        short: "500 BC",   title: "Persian Empire & Restoration", date: "c. 500 BC", file: "data/eras/world_bc500.geojson", desc: "Achaemenid Persia under Cyrus/Darius; Jewish exiles return to rebuild Jerusalem & Second Temple." },
  { id: "bc323",        short: "323 BC",   title: "Alexander the Great", date: "323 BC", file: "data/eras/world_bc323.geojson", desc: "Hellenistic conquest sweeps Greece, Egypt, Judea, Mesopotamia, and Persia (Daniel 8)." },
  { id: "bc100",        short: "100 BC",   title: "Hasmonean Judea", date: "c. 100 BC", file: "data/eras/world_bc100.geojson", desc: "Independent Hasmonean kingdom between crumbling Seleucid & Ptolemaic empires; rising Rome." },
  { id: "bc1",          short: "1 BC",     title: "Roman Empire & Birth of Jesus", date: "c. 1 BC", file: "data/eras/world_bc1.geojson", desc: "Pax Romana under Augustus; Herod the Great rebuilds the Temple in Jerusalem; Jesus born in Bethlehem." },
  { id: "ad100",        short: "100 AD",   title: "Apostolic Age & Early Church", date: "c. 100 AD", file: "data/eras/world_100.geojson", desc: "Gospel spreads across Roman Empire from Judea to Antioch, Asia Minor, Greece, and Rome." },
];

// Approximate polygons for the Twelve Tribes of Israel (Joshua 13–21)
export const TWELVE_TRIBES = [
  { name: "Asher",    color: "#38bdf8", coords: [[32.62,35.02],[33.30,35.22],[33.24,35.42],[32.78,35.33],[32.62,35.12]] },
  { name: "Naphtali", color: "#4ade80", coords: [[32.65,35.35],[33.24,35.42],[33.26,35.63],[32.72,35.60],[32.65,35.45]] },
  { name: "Zebulun",  color: "#a78bfa", coords: [[32.62,35.12],[32.78,35.33],[32.74,35.44],[32.57,35.32]] },
  { name: "Issachar", color: "#fbbf24", coords: [[32.42,35.26],[32.65,35.34],[32.65,35.56],[32.42,35.56]] },
  { name: "Manasseh (West)", color: "#f97316", coords: [[32.18,34.86],[32.62,34.96],[32.62,35.12],[32.42,35.26],[32.42,35.56],[32.13,35.53],[32.16,35.12]] },
  { name: "Manasseh (East)", color: "#fb923c", coords: [[32.22,35.56],[33.10,35.62],[33.18,36.25],[32.25,36.20]] },
  { name: "Ephraim",  color: "#60a5fa", coords: [[31.88,34.90],[32.18,34.86],[32.16,35.12],[32.13,35.53],[31.86,35.50]] },
  { name: "Dan",      color: "#2dd4bf", coords: [[31.74,34.68],[32.12,34.77],[32.02,34.96],[31.73,34.96]] },
  { name: "Benjamin", color: "#c084fc", coords: [[31.74,34.96],[31.88,34.90],[31.86,35.50],[31.73,35.50],[31.75,35.15]] },
  { name: "Gad",      color: "#34d399", coords: [[31.75,35.55],[32.22,35.56],[32.25,36.12],[31.75,36.02]] },
  { name: "Reuben",   color: "#f472b6", coords: [[31.42,35.55],[31.75,35.55],[31.75,36.02],[31.44,35.95]] },
  { name: "Judah",    color: "#fbbf24", coords: [[31.05,34.65],[31.73,34.65],[31.75,35.42],[31.02,35.40]] },
  { name: "Simeon",   color: "#f87171", coords: [[30.92,34.48],[31.38,34.55],[31.36,34.92],[30.96,34.90]] },
];

// Curated Biblical Journeys with waypoints, scripture refs & descriptions
export const JOURNEYS = [
  {
    id: "abraham",
    name: "Abraham's Journey to Canaan",
    era: "c. 2090 BC",
    ref: "Gen 11:31 – 13:18",
    color: "#fbbf24",
    stops: [
      { name: "Ur of the Chaldeans", lat: 30.9625, lng: 46.1031, ref: "Gen 11:31", desc: "Terah and Abram depart Ur along the Euphrates valley toward Canaan." },
      { name: "Babylon Region", lat: 32.5433, lng: 44.4222, ref: "Gen 11:28", desc: "Traveling northwest along the fertile Euphrates trade corridor." },
      { name: "Haran", lat: 36.8639, lng: 39.0314, ref: "Gen 12:1–5", desc: "God calls Abram: 'Go from your country… to the land I will show you.'" },
      { name: "Damascus", lat: 33.5138, lng: 36.2765, ref: "Gen 14:15", desc: "Crossroads oasis entering the Levant." },
      { name: "Shechem", lat: 32.2136, lng: 35.2819, ref: "Gen 12:6–7", desc: "First altar built in Canaan by the Oak of Moreh." },
      { name: "Bethel", lat: 31.9297, lng: 35.2208, ref: "Gen 12:8", desc: "Abram pitches his tent between Bethel and Ai and calls on the Lord." },
      { name: "Egypt (Goshen/Memphis)", lat: 30.1294, lng: 31.3075, ref: "Gen 12:10–20", desc: "Temporary sojourn during severe famine in Canaan." },
      { name: "Hebron (Mamre)", lat: 31.5247, lng: 35.1108, ref: "Gen 13:18", desc: "Abram settles by the Oaks of Mamre and purchases Machpelah." },
    ],
  },
  {
    id: "exodus",
    name: "The Exodus & Mount Sinai",
    era: "c. 1446 BC",
    ref: "Exod 12 – 19; Num 33",
    color: "#4ade80",
    stops: [
      { name: "Rameses (Goshen)", lat: 30.7867, lng: 31.8211, ref: "Exod 12:37", desc: "Israel departs Egypt after the Passover night." },
      { name: "Succoth", lat: 30.5519, lng: 32.1003, ref: "Exod 12:37", desc: "First encampment along the eastern Delta edge." },
      { name: "Etham / Red Sea Crossing", lat: 29.9668, lng: 32.5498, ref: "Exod 14:21–22", desc: "The Lord parts the waters; Israel crosses on dry ground." },
      { name: "Marah", lat: 29.3547, lng: 32.9803, ref: "Exod 15:23–25", desc: "Bitter waters made sweet." },
      { name: "Elim", lat: 29.2775, lng: 32.9869, ref: "Exod 15:27", desc: "Oasis of twelve springs and seventy palm trees." },
      { name: "Rephidim", lat: 28.7167, lng: 33.6167, ref: "Exod 17:1–16", desc: "Water from the rock; victory over Amalek." },
      { name: "Mount Sinai (Horeb)", lat: 28.5394, lng: 33.9750, ref: "Exod 19–24", desc: "The Ten Commandments and the Tabernacle blueprint given to Moses." },
      { name: "Kadesh-barnea", lat: 30.6489, lng: 34.4217, ref: "Num 13–14", desc: "Twelve spies sent into Canaan; 38 years of wilderness sojourn follow." },
      { name: "Mount Nebo (Pisgah)", lat: 31.7675, lng: 35.7253, ref: "Deut 34:1–5", desc: "Moses views the Promised Land from east of the Jordan." },
    ],
  },
  {
    id: "conquest",
    name: "Joshua's Conquest of Canaan",
    era: "c. 1406 BC",
    ref: "Josh 3 – 12",
    color: "#f97316",
    stops: [
      { name: "Shittim (Jordan Plains)", lat: 31.8386, lng: 35.6378, ref: "Josh 3:1", desc: "Israel prepares to cross the flooded Jordan River." },
      { name: "Gilgal", lat: 31.8744, lng: 35.4694, ref: "Josh 4:19", desc: "Twelve memorial stones erected; base camp of Israel." },
      { name: "Jericho", lat: 31.8708, lng: 35.4442, ref: "Josh 6:20", desc: "The walls of Jericho collapse on the seventh day." },
      { name: "Ai", lat: 31.9169, lng: 35.2611, ref: "Josh 8:1–29", desc: "Central highland ridge captured." },
      { name: "Gibeon", lat: 31.8492, lng: 35.1856, ref: "Josh 10:12", desc: "Battle of Beth-horon; sun stands still over Gibeon." },
      { name: "Lachish & Hebron", lat: 31.5653, lng: 34.8492, ref: "Josh 10:31–37", desc: "Southern campaign defeats the five Amorite kings." },
      { name: "Hazor", lat: 33.0169, lng: 35.5681, ref: "Josh 11:10", desc: "Northern coalition defeated at the head of all those kingdoms." },
      { name: "Shiloh", lat: 32.0558, lng: 35.2894, ref: "Josh 18:1", desc: "The Tabernacle is pitched and tribal allotments divided." },
    ],
  },
  {
    id: "exile",
    name: "Babylonian Exile & Return",
    era: "586 – 538 BC",
    ref: "2 Kgs 25; Ezra 1–2",
    color: "#fb7185",
    stops: [
      { name: "Jerusalem (Fallen 586 BC)", lat: 31.7767, lng: 35.2342, ref: "2 Kgs 25:8–11", desc: "Solomon's Temple and walls burned by Nebuchadnezzar." },
      { name: "Riblah", lat: 34.4567, lng: 36.5614, ref: "2 Kgs 25:20–21", desc: "Staging base of Babylon along the Orontes River." },
      { name: "Carchemish", lat: 36.8289, lng: 38.0156, ref: "Jer 46:2", desc: "Northern Euphrates crossing following the route of deportation." },
      { name: "Babylon", lat: 32.5433, lng: 44.4222, ref: "Ps 137:1", desc: "70 years of exile along the rivers of Babylon." },
      { name: "Susa (Shushan)", lat: 32.1892, lng: 48.2578, ref: "Esth 1:2; Neh 1:1", desc: "Persian winter capital; scene of Esther and Nehemiah." },
      { name: "Ecbatana", lat: 34.7992, lng: 48.5147, ref: "Ezra 6:2", desc: "Scroll of Cyrus's decree discovered in the royal archive." },
      { name: "Jerusalem (Restored)", lat: 31.7767, lng: 35.2342, ref: "Ezra 6:15; Neh 6:15", desc: "Second Temple dedicated (516 BC); walls rebuilt under Nehemiah (445 BC)." },
    ],
  },
  {
    id: "jesus_life",
    name: "Life & Ministry of Jesus",
    era: "c. 4 BC – 30 AD",
    ref: "Matt, Mark, Luke, John",
    color: "#7dcfff",
    stops: [
      { name: "Bethlehem", lat: 31.7044, lng: 35.2075, ref: "Luke 2:4–7", desc: "Birth of Jesus in the City of David." },
      { name: "Egypt (Flight)", lat: 30.0444, lng: 31.2357, ref: "Matt 2:13–15", desc: "Holy family flees Herod's decree." },
      { name: "Nazareth", lat: 32.7021, lng: 35.2978, ref: "Luke 2:39–51", desc: "Childhood and youth of Jesus in lower Galilee." },
      { name: "Jordan Baptism Site", lat: 31.8364, lng: 35.5469, ref: "Matt 3:13–17", desc: "Baptism by John and opening of public ministry." },
      { name: "Cana of Galilee", lat: 32.7478, lng: 35.3392, ref: "John 2:1–11", desc: "First miraculous sign: water turned into wine." },
      { name: "Capernaum", lat: 32.8808, lng: 35.5750, ref: "Matt 4:13", desc: "Headquarters of Jesus' Galilean ministry." },
      { name: "Caesarea Philippi", lat: 33.2489, lng: 35.6947, ref: "Matt 16:13–18", desc: "Peter's confession: 'You are the Christ.'" },
      { name: "Samaria (Sychar)", lat: 32.2128, lng: 35.2847, ref: "John 4:5–42", desc: "Living water discourse at Jacob's Well." },
      { name: "Jericho", lat: 31.8569, lng: 35.4600, ref: "Luke 19:1–10", desc: "Healing of blind Bartimaeus and encounter with Zacchaeus." },
      { name: "Jerusalem (Passion & Resurrection)", lat: 31.7767, lng: 35.2342, ref: "Luke 19–24", desc: "Triumphal Entry, Last Supper, Crucifixion, and Empty Tomb." },
    ],
  },
  {
    id: "paul1",
    name: "Paul's 1st Missionary Journey",
    era: "c. 46–48 AD",
    ref: "Acts 13 – 14",
    color: "#bb9af7",
    stops: [
      { name: "Antioch (Syria)", lat: 36.2021, lng: 36.1604, ref: "Acts 13:1–3", desc: "Sending church commissions Barnabas and Saul." },
      { name: "Seleucia Pieria", lat: 36.1208, lng: 35.9258, ref: "Acts 13:4", desc: "Mediterranean port of Antioch." },
      { name: "Salamis (Cyprus)", lat: 35.1847, lng: 33.9022, ref: "Acts 13:5", desc: "Preaching in the synagogues of Cyprus." },
      { name: "Paphos", lat: 34.7564, lng: 32.4067, ref: "Acts 13:6–12", desc: "Proconsul Sergius Paulus believes; Saul called Paul." },
      { name: "Perga", lat: 36.9608, lng: 30.8533, ref: "Acts 13:13", desc: "John Mark returns to Jerusalem." },
      { name: "Pisidian Antioch", lat: 38.3056, lng: 31.1894, ref: "Acts 13:14–52", desc: "Landmark synagogue sermon; turning to the Gentiles." },
      { name: "Iconium", lat: 37.8715, lng: 32.4846, ref: "Acts 14:1–6", desc: "Great number of Jews and Greeks believe." },
      { name: "Lystra", lat: 37.5756, lng: 32.4547, ref: "Acts 14:8–20", desc: "Paul stoned and left for dead, then rises and re-enters." },
      { name: "Derbe", lat: 37.3431, lng: 33.3619, ref: "Acts 14:20–21", desc: "Easternmost turn-around; revisiting churches back to Antioch." },
    ],
  },
  {
    id: "paul2",
    name: "Paul's 2nd Missionary Journey",
    era: "c. 49–52 AD",
    ref: "Acts 15:36 – 18:22",
    color: "#38bdf8",
    stops: [
      { name: "Antioch (Syria)", lat: 36.2021, lng: 36.1604, ref: "Acts 15:40", desc: "Paul and Silas depart overland through Cilicia." },
      { name: "Lystra / Derbe", lat: 37.5756, lng: 32.4547, ref: "Acts 16:1–3", desc: "Timothy joins the missionary team." },
      { name: "Troas", lat: 39.7564, lng: 26.1528, ref: "Acts 16:8–10", desc: "Macedonian vision: 'Come over and help us!'" },
      { name: "Philippi", lat: 41.0128, lng: 24.2869, ref: "Acts 16:12–40", desc: "Lydia's household & Philippian jailer converted; first church in Europe." },
      { name: "Thessalonica", lat: 40.6401, lng: 22.9444, ref: "Acts 17:1–9", desc: "Three Sabbaths reasoning in the synagogue." },
      { name: "Berea", lat: 40.5219, lng: 22.2025, ref: "Acts 17:10–14", desc: "Noble Bereans examine the Scriptures daily." },
      { name: "Athens", lat: 37.9715, lng: 23.7257, ref: "Acts 17:16–34", desc: "Areopagus address: 'To the Unknown God.'" },
      { name: "Corinth", lat: 37.9061, lng: 22.8803, ref: "Acts 18:1–18", desc: "18 months with Aquila & Priscilla; writes 1–2 Thessalonians." },
      { name: "Ephesus", lat: 37.9411, lng: 27.3419, ref: "Acts 18:19–21", desc: "Brief visit before sailing back to Caesarea & Jerusalem." },
      { name: "Caesarea Maritima", lat: 32.5000, lng: 34.8906, ref: "Acts 18:22", desc: "Returns safely to Judea and Antioch." },
    ],
  },
  {
    id: "paul3",
    name: "Paul's 3rd Missionary Journey",
    era: "c. 53–57 AD",
    ref: "Acts 18:23 – 21:17",
    color: "#f472b6",
    stops: [
      { name: "Antioch (Syria)", lat: 36.2021, lng: 36.1604, ref: "Acts 18:23", desc: "Strengthens disciples through Galatia & Phrygia." },
      { name: "Ephesus (3 Years)", lat: 37.9411, lng: 27.3419, ref: "Acts 19:1–41", desc: "Hall of Tyrannus; entire province of Asia hears the word." },
      { name: "Macedonia / Philippi", lat: 41.0128, lng: 24.2869, ref: "Acts 20:1–2", desc: "Gathers relief offering for Jerusalem." },
      { name: "Corinth (3 Months)", lat: 37.9061, lng: 22.8803, ref: "Acts 20:2–3", desc: "Writes the Epistle to the Romans." },
      { name: "Troas", lat: 39.7564, lng: 26.1528, ref: "Acts 20:6–12", desc: "Eutychus restored to life during midnight gathering." },
      { name: "Miletus", lat: 37.5303, lng: 27.2781, ref: "Acts 20:17–38", desc: "Tearful farewell speech to the Ephesian elders." },
      { name: "Rhodes", lat: 36.4412, lng: 28.2225, ref: "Acts 21:1", desc: "Fast sailing leg across the Aegean." },
      { name: "Tyre & Ptolemais", lat: 33.2705, lng: 35.2038, ref: "Acts 21:3–7", desc: "Prophets warn of chains awaiting Paul in Jerusalem." },
      { name: "Jerusalem", lat: 31.7767, lng: 35.2342, ref: "Acts 21:15–17", desc: "Delivers offering; arrested in the Temple courts." },
    ],
  },
  {
    id: "paul_rome",
    name: "Paul's Voyage to Rome",
    era: "c. 59–60 AD",
    ref: "Acts 27 – 28",
    color: "#fbbf24",
    stops: [
      { name: "Caesarea Maritima", lat: 32.5000, lng: 34.8906, ref: "Acts 27:1", desc: "Paul appeals to Caesar and boards a ship with centurion Julius." },
      { name: "Sidon", lat: 33.5606, lng: 35.3758, ref: "Acts 27:3", desc: "Julius kindly lets Paul visit friends." },
      { name: "Myra (Lycia)", lat: 36.2597, lng: 29.9853, ref: "Acts 27:5–6", desc: "Transfers to an Alexandrian grain ship bound for Italy." },
      { name: "Fair Havens (Crete)", lat: 34.9292, lng: 24.8058, ref: "Acts 27:8–12", desc: "Paul warns against sailing late in the season." },
      { name: "Malta (Shipwreck)", lat: 35.9489, lng: 14.3758, ref: "Acts 27:39 – 28:1", desc: "After 14 days in the Euroclydon storm, all 276 survive ashore." },
      { name: "Syracuse (Sicily)", lat: 37.0755, lng: 15.2866, ref: "Acts 28:12", desc: "Three-day stop after wintering on Malta." },
      { name: "Puteoli (Bay of Naples)", lat: 40.8225, lng: 14.1228, ref: "Acts 28:13–14", desc: "Warm welcome by local Italian believers." },
      { name: "Rome", lat: 41.9028, lng: 12.4964, ref: "Acts 28:16–31", desc: "Two years proclaiming the Kingdom unhindered in the capital of the Empire." },
    ],
  },
];

// 9 Complete 3D Biblical Structures (built to cubit proportions)
// 1 Royal Cubit ≈ 0.4572 m (18 in)
export const STRUCTURES = [
  {
    id: "solomon_temple",
    name: "Solomon's Temple",
    subtitle: "First Temple on Mount Moriah",
    ref: "1 Kgs 6–7; 2 Chr 3–4",
    era: "c. 960 BC",
    lengthCubits: 60, widthCubits: 20, heightCubits: 30,
    dimsNote: "Main Sanctuary (plus 10-cubit Porch & 3-story side chambers)",
    summary: "Built by King Solomon with dressed limestone, cedar of Lebanon, and pure hammered gold overlays. Faced east with the twin bronze pillars Jachin and Boaz and the giant Molten Sea resting on twelve bronze oxen.",
    materials: ["Dressed Limestone", "Cedar of Lebanon", "Hammered Gold", "Cast Bronze"],
    hotspots: [
      { id: "pillars", num: 1, title: "Jachin & Boaz", ref: "1 Kgs 7:15–22", pos: [0, 7.2, 16.5], desc: "Twin cast-bronze pillars 18 cubits high with lily-work and pomegranate capitals flanking the Porch (Ulam)." },
      { id: "porch", num: 2, title: "The Porch (Ulam)", ref: "1 Kgs 6:3", pos: [0, 10.5, 13.0], desc: "20 cubits wide by 10 cubits deep monumental vestibule leading into the main sanctuary." },
      { id: "holy_place", num: 3, title: "Holy Place (Hekhal)", ref: "1 Kgs 6:17", pos: [0, 5.2, 2.0], desc: "40 × 20 × 30 cubit golden hall holding ten lampstands, ten tables, and the cedar Altar of Incense." },
      { id: "debir", num: 4, title: "Most Holy Place (Debir)", ref: "1 Kgs 6:19–28", pos: [0, 5.0, -9.2], desc: "A perfect 20 × 20 × 20 cubit inner cube lined with pure gold housing the Ark beneath 10-cubit golden cherubim." },
      { id: "molten_sea", num: 5, title: "The Molten Sea", ref: "1 Kgs 7:23–26", pos: [9.5, 2.6, 22.5], desc: "Massive bronze basin 10 cubits across holding ~2,000 baths of water, resting on twelve bronze oxen facing all four compass points." },
      { id: "altar", num: 6, title: "Great Bronze Altar", ref: "2 Chr 4:1", pos: [0, 3.8, 25.5], desc: "20 × 20 × 10 cubit sacrificial altar positioned directly east of the sanctuary entrance." },
      { id: "chambers", num: 7, title: "3-Story Side Chambers", ref: "1 Kgs 6:5–10", pos: [-8.2, 5.0, -2.0], desc: "Tiered cedar storerooms surrounding the north, west, and south walls resting on stepped limestone ledges." },
    ],
  },
  {
    id: "tabernacle",
    name: "The Tabernacle",
    subtitle: "Wilderness Sanctuary of Moses",
    ref: "Exod 25–27; 36–40",
    era: "c. 1445 BC",
    lengthCubits: 100, widthCubits: 50, heightCubits: 10,
    dimsNote: "Outer Courtyard 100×50 cubits; Tent 30×10×10 cubits",
    summary: "Portable sanctuary constructed at Mount Sinai so God might dwell among Israel during the Exodus. Enclosed by fine white linen curtains hung on 60 pillars with bronze bases and silver caps.",
    materials: ["Acacia Wood", "Gold & Silver", "Bronze", "Blue/Purple/Scarlet Linen", "Ram & Goat Skins"],
    hotspots: [
      { id: "gate", num: 1, title: "East Gate Curtain", ref: "Exod 27:16", pos: [0, 2.2, 22.0], desc: "20-cubit embroidered screen in blue, purple, scarlet yarn and fine twisted linen." },
      { id: "b_altar", num: 2, title: "Bronze Altar", ref: "Exod 27:1–8", pos: [0, 2.0, 12.0], desc: "5 × 5 × 3 cubit acacia-wood altar overlaid with bronze, horned at its four corners." },
      { id: "laver", num: 3, title: "Bronze Laver", ref: "Exod 30:17–21", pos: [0, 1.8, 4.5], desc: "Basin cast from the bronze mirrors of serving women for priestly washing." },
      { id: "tent", num: 4, title: "Tent of Meeting", ref: "Exod 26:1–30", pos: [0, 4.8, -7.0], desc: "30 × 10 × 10 cubit gold-plated acacia frame covered by 4 layered drapes." },
      { id: "holy", num: 5, title: "Holy Place Furnishings", ref: "Exod 25:23–40", pos: [0, 2.0, -4.5], desc: "Houses the Golden Lampstand (south), Table of Showbread (north), and Altar of Incense." },
      { id: "mhp", num: 6, title: "Most Holy Place & Ark", ref: "Exod 26:33–34", pos: [0, 2.4, -10.8], desc: "Separated by the embroidered Veil; holds the Ark of the Covenant under the Shekinah glory cloud." },
    ],
  },
  {
    id: "noahs_ark",
    name: "Noah's Ark",
    subtitle: "Deluge Vessel of Gopher Wood",
    ref: "Gen 6:14–16",
    era: "Antediluvian Era",
    lengthCubits: 300, widthCubits: 50, heightCubits: 30,
    dimsNote: "300×50×30 cubits (≈137 × 23 × 13.7 m) — 6:1 naval ratio!",
    summary: "Remarkably engineered with a 6:1 length-to-beam stability ratio used in modern cargo ships. Three interior decks, sealed inside and out with pitch, a single side door, and a 1-cubit roof ventilation skylight running its length.",
    materials: ["Gopher Wood", "Pitch (Bitumen)", "Timber Bracing"],
    hotspots: [
      { id: "hull", num: 1, title: "Pitch-Sealed Hull", ref: "Gen 6:14", pos: [0, 2.5, 11.0], desc: "300 cubits long (~450 ft) and 50 cubits wide (~75 ft), waterproofed inside and out with pitch." },
      { id: "decks", num: 2, title: "Three Interior Decks", ref: "Gen 6:16", pos: [6.0, 2.8, 0.0], desc: "Lower, second, and third decks providing ~95,000+ sq ft of enclosed floor area." },
      { id: "skylight", num: 3, title: "1-Cubit Roof Opening", ref: "Gen 6:16", pos: [0, 6.2, -10.0], desc: "Continuous raised clerestory skylight running beneath the central ridge for light and airflow." },
      { id: "door", num: 4, title: "Side Entrance Door", ref: "Gen 6:16; 7:16", pos: [6.5, 2.0, 4.8], desc: "Single massive boarding door positioned in the side of the hull." },
      { id: "compartments", num: 5, title: "Interior Rooms (Qinnim)", ref: "Gen 6:14", pos: [-4.0, 2.4, -5.0], desc: "Partitioned stalls and food storage bays organized down a central spine." },
    ],
  },
  {
    id: "herod_temple",
    name: "Herod's Second Temple",
    subtitle: "Grand Temple Mount Complex",
    ref: "John 2:20; Mark 13:1–2",
    era: "c. 20 BC – 70 AD",
    lengthCubits: 1000, widthCubits: 600, heightCubits: 100,
    dimsNote: "Sanctuary 100 cubits tall; Platform ≈ 150,000 m² (37 acres)",
    summary: "Expanded by Herod the Great into one of antiquity's grandest architectural platforms. Gleaming white limestone veined with gold rose 100 cubits high above the marble Royal Stoa and Court of the Gentiles.",
    materials: ["Herodian Ashlar Limestone", "White Marble", "Gold Plate", "Cedar"],
    hotspots: [
      { id: "sanctuary", num: 1, title: "White & Gold Sanctuary", ref: "Matt 24:1", pos: [0, 9.5, 0], desc: "Rebuilt 100 cubits high and wide across the facade, plated with dazzling gold sheets facing east." },
      { id: "gentiles", num: 2, title: "Court of the Gentiles", ref: "John 2:14–16", pos: [14, 1.5, 11], desc: "Vast outer paved plaza open to all nations, ringed by monumental colonnades." },
      { id: "stoa", num: 3, title: "Royal Stoa", ref: "Josephus Ant. 15", pos: [0, 4.2, 22], desc: "Colossal basilica along the southern edge featuring 162 Corinthian columns." },
      { id: "solomon_col", num: 4, title: "Solomon's Colonnade", ref: "John 10:23; Acts 3:11", pos: [19, 3.0, -2], desc: "Eastern covered portico where Jesus taught and the early Jerusalem church gathered." },
      { id: "antonia", num: 5, title: "Antonia Fortress", ref: "Acts 21:31–37", pos: [-16, 6.5, -18], desc: "Roman garrison fortress guarding the northwest corner of the Temple platform." },
      { id: "women", num: 6, title: "Court of Women", ref: "Mark 12:41–44", pos: [0, 2.2, 8.2], desc: "Inner walled courtyard featuring the 13 trumpet-shaped treasury chests." },
    ],
  },
  {
    id: "babel",
    name: "Tower of Babel",
    subtitle: "Mesopotamian Stepped Ziggurat",
    ref: "Gen 11:1–9",
    era: "Post-Flood Plain of Shinar",
    lengthCubits: 180, widthCubits: 180, heightCubits: 180,
    dimsNote: "Etemenanki-inspired 7-tier kiln-brick ziggurat",
    summary: "Constructed on the alluvial plain of Shinar using kiln-baked bricks and bitumen mortar rather than stone. Modeled after the great Mesopotamian stepped ziggurat tradition (Etemenanki in Babylon) with triple grand axial stairways.",
    materials: ["Kiln-Fired Mudbrick", "Bitumen Mortar", "Glazed Blue Brick Summit"],
    hotspots: [
      { id: "stairs", num: 1, title: "Triple Grand Stairway", ref: "Gen 11:4", pos: [0, 4.2, 16.0], desc: "Monumental central staircase flanked by two diagonal ramps ascending the lower terraces." },
      { id: "brick", num: 2, title: "Baked Brick & Bitumen", ref: "Gen 11:3", pos: [10.0, 2.4, 8.0], desc: "'Come, let us make bricks and burn them thoroughly.' Bitumen served as waterproof mortar." },
      { id: "terraces", num: 3, title: "Seven Stepped Tiers", ref: "Gen 11:4", pos: [-7.0, 10.5, 4.0], desc: "Receding concentric platforms symbolizing a stairway linking heaven and earth." },
      { id: "summit", num: 4, title: "Summit Sanctuary", ref: "Gen 11:4", pos: [0, 18.8, 0], desc: "Glazed lapis-blue temple crown at the apex ('its top in the heavens')." },
    ],
  },
  {
    id: "ark_covenant",
    name: "Ark of the Covenant",
    subtitle: "Mercy Seat & Golden Cherubim",
    ref: "Exod 25:10–22",
    era: "c. 1445 BC",
    lengthCubits: 2.5, widthCubits: 1.5, heightCubits: 1.5,
    dimsNote: "2.5 × 1.5 × 1.5 cubits (≈ 114 × 69 × 69 cm)",
    summary: "Most sacred artifact of Israel: an acacia-wood chest overlaid inside and out with pure gold, edged with a crown molding, carried on gold-plated poles, and topped by the solid gold Mercy Seat (Kapporet) guarded by facing cherubim.",
    materials: ["Acacia Wood", "Pure Overlaid Gold", "Solid Beaten Gold"],
    hotspots: [
      { id: "chest", num: 1, title: "Gold-Overlaid Chest", ref: "Exod 25:10–11", pos: [0, 1.4, 2.4], desc: "Contains the stone tablets of the Ten Commandments, Aaron's budding rod, and a jar of manna (Heb 9:4)." },
      { id: "mercy", num: 2, title: "Mercy Seat (Kapporet)", ref: "Exod 25:17", pos: [0, 2.8, 0.2], desc: "Solid pure gold lid sprinkled with blood on the Day of Atonement (Lev 16)." },
      { id: "cherubim", num: 3, title: "Facing Cherubim", ref: "Exod 25:18–20", pos: [-2.1, 5.2, 0.0], desc: "Two beaten-gold cherubim with outstretched wings overshadowing the atonement cover." },
      { id: "poles", num: 4, title: "Permanent Carrying Poles", ref: "Exod 25:13–15", pos: [3.8, 1.1, 2.3], desc: "Acacia poles overlaid with gold passed through four cast-gold rings; never removed." },
    ],
  },
  {
    id: "ezekiel_temple",
    name: "Ezekiel's Visionary Temple",
    subtitle: "Prophetic Symmetrical Sanctuary",
    ref: "Ezek 40–42; 47",
    era: "c. 573 BC (Vision)",
    lengthCubits: 500, widthCubits: 500, heightCubits: 40,
    dimsNote: "500 × 500 cubit outer wall; monumental six-chambered gates",
    summary: "Envisioned by Ezekiel during exile in Babylon: a perfectly symmetrical square sacred precinct with monumental north, east, and south six-chambered gates, inner courts, central elevated sanctuary, and a healing river flowing eastward from the threshold.",
    materials: ["White Stone", "Cedar Paneling", "Bronze", "Palm & Cherubim Reliefs"],
    hotspots: [
      { id: "east_gate", num: 1, title: "Monumental East Gate", ref: "Ezek 40:6–16", pos: [0, 3.8, 22.0], desc: "Three guard chambers on each side echoing Solomon-era royal gatehouses." },
      { id: "outer", num: 2, title: "500-Cubit Square Wall", ref: "Ezek 42:15–20", pos: [20, 3.0, 0], desc: "Separates the holy precinct from the common ground on all four compass sides." },
      { id: "inner_sanct", num: 3, title: "Elevated Sanctuary", ref: "Ezek 41:1–4", pos: [0, 7.8, -6.5], desc: "Reached by ten steps; paneled in cedar carved with alternating cherubim and palm trees." },
      { id: "river", num: 4, title: "River from the Threshold", ref: "Ezek 47:1–12", pos: [6.5, 0.7, 13.0], desc: "Living water trickling beneath the south-east threshold, deepening into a mighty river that heals the Dead Sea." },
    ],
  },
  {
    id: "new_jerusalem",
    name: "The New Jerusalem",
    subtitle: "Apocalyptic City of Pure Gold",
    ref: "Rev 21:10–27; 22:1–2",
    era: "Eternal Age (Vision)",
    lengthCubits: 12000, widthCubits: 12000, heightCubits: 12000,
    dimsNote: "12,000 stadia cubed (≈ 2,200 km per edge!)",
    summary: "John's breathtaking vision in Revelation: a colossal symmetrical city of pure transparent gold, walled by jasper resting on twelve jeweled foundations, entered through twelve gates of single pearls — lit solely by the Glory of God.",
    materials: ["Pure Crystal Gold", "Jasper Wall", "12 Gem Foundations", "12 Pearl Gates"],
    hotspots: [
      { id: "cube", num: 1, title: "12,000-Stadia Golden Cube", ref: "Rev 21:16", pos: [0, 12.5, 0], desc: "Length, width, and height are equal — mirroring the Most Holy Place expanded to cosmic scale." },
      { id: "foundations", num: 2, title: "Twelve Jeweled Foundations", ref: "Rev 21:19–20", pos: [11.5, 1.4, 11.5], desc: "Jasper, sapphire, chalcedony, emerald, sardonyx, carnelian, chrysolite, beryl, topaz, chrysoprase, jacinth, amethyst." },
      { id: "gates", num: 3, title: "Twelve Gates of Pearl", ref: "Rev 21:12, 21", pos: [0, 2.2, 13.6], desc: "Three pearly gates on each side inscribed with the Twelve Tribes of Israel — never shut." },
      { id: "river_life", num: 4, title: "River & Tree of Life", ref: "Rev 22:1–2", pos: [0, 3.0, 5.5], desc: "Crystal-clear river flowing from the central Throne down the golden street, nourishing the Tree of Life." },
    ],
  },
  {
    id: "menorah",
    name: "Golden Lampstand (Menorah)",
    subtitle: "Seven-Branched Beaten Gold",
    ref: "Exod 25:31–40",
    era: "c. 1445 BC",
    lengthCubits: 2, widthCubits: 2, heightCubits: 3.3,
    dimsNote: "Hammered from 1 talent of pure gold (≈ 34 kg / 75 lb)",
    summary: "Shaped from a single piece of hammered pure gold into a central shaft with six curving almond-blossom branches, crowned by seven perpetual olive-oil lamps illuminating the Holy Place.",
    materials: ["Single Talent of Pure Gold", "Olive Oil Lamps"],
    hotspots: [
      { id: "lamps", num: 1, title: "Seven Oil Lamps", ref: "Exod 25:37", pos: [0, 8.6, 0.2], desc: "Fed with beaten pure olive oil and trimmed daily by the priests." },
      { id: "branches", num: 2, title: "Six Almond Branches", ref: "Exod 25:32–36", pos: [-4.2, 5.8, 0.2], desc: "Three curving pairs decorated with calyxes, buds, and almond blossoms symbolizing life and watchfulness." },
      { id: "shaft", num: 3, title: "Central Shaft", ref: "Exod 25:34", pos: [0, 4.4, 0.3], desc: "Four stylized floral cups rising from the sculpted stepped tripod base." },
      { id: "base", num: 4, title: "Hammered Gold Base", ref: "Exod 25:31", pos: [0, 0.8, 1.5], desc: "Crafted together with the entire lampstand from one solid talent of pure gold." },
    ],
  },
];

// Unit conversion helpers (1 royal/standard biblical cubit ≈ 0.4572 m = 1.5 ft)
export function formatMeasure(cubits, unit = "cubits") {
  if (cubits >= 1000 && unit !== "stadia") {
    // New Jerusalem is in stadia (~185 m each)
  }
  if (unit === "meters") {
    const m = cubits * 0.4572;
    return m >= 1000 ? `${(m / 1000).toFixed(1)} km` : `${m.toFixed(m < 10 ? 2 : 1)} m`;
  }
  if (unit === "feet") {
    const ft = cubits * 1.5;
    return ft >= 5280 ? `${(ft / 5280).toFixed(1)} mi` : `${ft.toFixed(ft < 10 ? 1 : 0)} ft`;
  }
  return `${cubits} cub`;
}

export function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}
