import { createRequire } from 'node:module';
import { join } from 'node:path';

const require = createRequire(import.meta.url);
const sharp = require('../../astro-blog/node_modules/sharp');
const root = join(import.meta.dirname, '..');

await sharp(join(root, 'assets', 'workbench-icon.svg'), { density: 384 })
  .resize(512, 512, { fit: 'contain' })
  .png()
  .toFile(join(root, 'assets', 'icon.png'));

console.log('Rendered desktop/assets/icon.png');
