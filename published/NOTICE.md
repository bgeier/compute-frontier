# Compute Frontier data

These files are an export of Compute Frontier (https://github.com/bgeier/compute-frontier). The code
that makes them is MIT-licensed; the data stays under each source's own terms:

- `osm.json`, and the OpenStreetMap parts of `campuses.json` and `sites/`: © OpenStreetMap
  contributors, available under the Open Database License (ODbL) 1.0,
  https://opendatacommons.org/licenses/odbl/1-0/. If you pass on a database made from these
  files, it must stay under the ODbL.
- Epoch AI, "AI data centers": CC BY 4.0, https://epoch.ai/data/ai-data-centers
- WRI Aqueduct 4.0: CC BY 4.0
- NASA HAQAST / Copernicus Sentinel-5P NO2: Goldberg (GWU), 2024, NASA GES DISC,
  doi:10.5067/ACADNS5UBWPQ (contains modified Copernicus Sentinel data)
- NASA TEMPO NO2 (L3 V04), NASA ASDC, doi:10.5067/IS-40E/TEMPO/NO2_L3.004: free to use with attribution.
  Turned to the wind with ERA5 (contains modified Copernicus Climate Change Service information;
  neither the European Commission nor ECMWF is responsible for this use) from Open-Meteo.com, CC BY 4.0
- `imagery/` (on the data branch and the site): our yearly chips of each campus, made from
  Copernicus Sentinel-2 Level-2A data; contains modified Copernicus Sentinel data (year as in each
  image), free to use with this attribution
- Wikidata: CC0
- US Energy Information Administration (EIA-860M, EIA-861), SEC EDGAR, EPA ECHO and the FCC
  Census Block API: US government works, public domain
- `engine/data/planned.json`, `engine/data/underwater.json`, `engine/data/reported_users.json` and `engine/data/epoch_research.json`: our own
  research, each entry citing the pages it comes from

Claims about companies cite their sources, and unconfirmed ones say "reported". Corrections:
https://github.com/bgeier/compute-frontier/issues. Not investment advice.
