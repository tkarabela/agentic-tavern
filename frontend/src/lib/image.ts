/** An image file as PNG (a card's image must be one): a PNG as it is, any other image the browser can show drawn
 * into a canvas and encoded again. */
export async function toPng(file: Blob): Promise<Blob> {
  if (file.type === "image/png") return file;
  const bitmap = await createImageBitmap(file);
  const canvas = document.createElement("canvas");
  canvas.width = bitmap.width;
  canvas.height = bitmap.height;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("this browser cannot convert images");
  ctx.drawImage(bitmap, 0, 0);
  bitmap.close();
  return new Promise((resolve, reject) => {
    canvas.toBlob((b) => {
      if (b) resolve(b);
      else reject(new Error("the image could not be converted to PNG"));
    }, "image/png");
  });
}
