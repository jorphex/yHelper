import { getYlockerCycleImage } from "../../../cycle-image";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(_request: Request, { params }: { params: { product: string; nativeWeek: string } }) {
  return getYlockerCycleImage(params);
}
