import { describe, expect, it } from "vitest";
import { designCsvText, headerKey, parseStationCsv } from "./csv";

describe("headerKey", () => {
  it("lower-cases, drops units in brackets and punctuation", () => {
    expect(headerKey("Latitude (deg)")).toBe("latitude");
    expect(headerKey("East_m")).toBe("east m");
    expect(headerKey("  LON ")).toBe("lon");
  });
});

describe("parseStationCsv", () => {
  it("reads latitude/longitude columns as [lon, lat] in map mode", () => {
    expect(parseStationCsv("name,Latitude,Longitude\nA,31.5,-102.25\nB,32,-101\n", "map"))
      .toEqual([[-102.25, 31.5], [-101, 32]]);
  });
  it("accepts a byte-order mark, CRLF, semicolons, tabs and quotes", () => {
    expect(parseStationCsv("﻿\"lat\";\"lon\"\r\n31;-102\r\n\r\n", "map")).toEqual([[-102, 31]]);
    expect(parseStationCsv("lat\tlng\n31\t-102", "map")).toEqual([[-102, 31]]);
  });
  it("reads east/north (or x/y) columns in X–Y mode", () => {
    expect(parseStationCsv("station,easting (m),northing (m)\nS1,4000,5000", "xy")).toEqual([[4000, 5000]]);
    expect(parseStationCsv("x,y\n1,2", "xy")).toEqual([[1, 2]]);
    expect(parseStationCsv("east_m,north_m\n10,20", "xy")).toEqual([[10, 20]]);
  });
  it("prefers latitude/longitude on the map and east/north in X–Y when a file has both", () => {
    const text = "lat,lon,east,north\n31,-102,500,600";
    expect(parseStationCsv(text, "map")).toEqual([[-102, 31]]);
    expect(parseStationCsv(text, "xy")).toEqual([[500, 600]]);
  });
  it("uses east/north on the map when that is all the file has", () => {
    expect(parseStationCsv("east,north\n-102,31", "map")).toEqual([[-102, 31]]);
  });
  it("reads a headerless two-column file, first row included", () => {
    expect(parseStationCsv("31.5,-102.25\n32,-101", "map")).toEqual([[-102.25, 31.5], [-101, 32]]);
    expect(parseStationCsv("4000,5000\n6000,7000", "xy")).toEqual([[4000, 5000], [6000, 7000]]);
  });
  it("keeps a headerless map row as given when the first number cannot be a latitude", () => {
    expect(parseStationCsv("-102.25,31.5", "map")).toEqual([[-102.25, 31.5]]);
  });
  it("skips rows that are not numbers", () => {
    expect(parseStationCsv("lat,lon\n31,-102\nx,y\n,\n32,-101", "map")).toEqual([[-102, 31], [0, 0], [-101, 32]]);
  });
  it("reports unusable files", () => {
    expect(() => parseStationCsv("  \n\n", "map")).toThrow("The station file is empty.");
    expect(() => parseStationCsv("name,depth\nA,1", "map")).toThrow("No latitude/longitude or east/north columns were found.");
    expect(() => parseStationCsv("lat,lon\n31,-102", "xy")).toThrow("This file has latitude and longitude. Choose Map, then upload it again.");
    expect(() => parseStationCsv("lat,lon\nfoo,bar", "map"))
      .toThrow("No station coordinates were found. Use latitude and longitude, or east and north.");
  });
});

describe("designCsvText", () => {
  const design = {
    n_fixed: 1,
    stations: [[1000.04, 2000], [3000.26, 4000.5]],
    stations_ll: [[31.1234567, -102.5], [31.2, -102.4]],
  };
  it("writes latitude and longitude in map mode", () => {
    expect(designCsvText(design, "map")).toBe(
      "name,latitude,longitude,east_m,north_m,role\n" +
      "F01,31.123457,-102.500000,1000.0,2000.0,fixed\n" +
      "S01,31.200000,-102.400000,3000.3,4000.5,new"
    );
  });
  it("writes metres only in X–Y mode or without stations_ll", () => {
    const expected = "name,east_m,north_m,role\nF01,1000.0,2000.0,fixed\nS01,3000.3,4000.5,new";
    expect(designCsvText(design, "xy")).toBe(expected);
    expect(designCsvText({ n_fixed: 1, stations: design.stations }, "map")).toBe(expected);
  });
});
