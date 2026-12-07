import { NextResponse } from "next/server";
import demoPresets from "@/data/demoPresets.json";

export async function GET() {
  return NextResponse.json(demoPresets);
}
