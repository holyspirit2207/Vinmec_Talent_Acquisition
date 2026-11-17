# Bundled geographic data sources

Retrieved 2026-11-17. The application reads only the compact derived
`backend/app/upload/geo_data/areas.json`; it performs no runtime or development
geocoding/network lookup.

## Current 34-province and commune/ward centres

- Source: https://github.com/open-admin-data/vietnam-administrative-divisions
- Revision: `54cdb052284b02e75dfaa44089ca383aa12c57db`
- Licence: Creative Commons Attribution 4.0 International (CC BY 4.0),
  https://creativecommons.org/licenses/by/4.0/
- Retained/derived fields: Vietnamese province name, Vietnamese commune/ward name,
  latitude and longitude. Hospital lookup points are the corresponding bundled
  administrative-area centres, selected by hospital location; they are deliberately
  approximate and are not geocoded hospital/street coordinates.
- Required attribution: “Open Admin Data — Vietnam Administrative Divisions,
  https://github.com/open-admin-data/vietnam-administrative-divisions, licensed under
  CC BY 4.0. Adapted into a compact name and centre-coordinate lookup table.”

## Legacy 63-province and district names

- Source: https://github.com/thanglequoc/vietnamese-provinces-database
- Revision/tag: `v2.4.1` (`fc33b7411ec4e3697817fab8118718a8d39ef090`)
- Licence: MIT.
- Retained/derived fields: Vietnamese province and district names only. A legacy name
  receives coordinates only when the CC BY current-area table contains the same unique
  area within the same province. The legacy Hồ Chí Minh Quận 1 centre is the rounded
  centroid of its three exact same-name successor wards with CC BY coordinates (Tân
  Định, Bến Thành and Cầu Ông Lãnh). Otherwise its centre is omitted and distance
  remains `Không xác định`.
- MIT notice:

  > MIT License
  >
  > Copyright (c) 2021 Thang Le Quoc
  >
  > Permission is hereby granted, free of charge, to any person obtaining a copy
  > of this software and associated documentation files (the “Software”), to deal
  > in the Software without restriction, including without limitation the rights
  > to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
  > copies of the Software, and to permit persons to whom the Software is furnished
  > to do so, subject to the following conditions:
  >
  > The above copyright notice and this permission notice shall be included in all
  > copies or substantial portions of the Software.
  >
  > THE SOFTWARE IS PROVIDED “AS IS”, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
  > IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
  > FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
  > AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
  > LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
  > OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
  > SOFTWARE.

No content from `provinces.open-api.vn` is retained or used. Areas without a centre in
the two sources above do not receive guessed or province-level fallback coordinates.
