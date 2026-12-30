// Regenerate after editing the manual generator's capability tables.
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const source = fs.readFileSync(path.join(root, 'web/app.js'), 'utf8');
const tables = source.slice(source.indexOf('const VIDEO_MODEL_CAPS'), source.indexOf('const app = createApp'));
const catalog = vm.runInNewContext(tables + '\n({image: IMAGE_MODEL_CAPS, video: VIDEO_MODEL_CAPS})');
const keys = Object.fromEntries([...source.matchAll(/'([^'\n]+)': config\.(\w+ApiKey),/g)].map(m => [m[1], m[2]]));
for (const [model, caps] of Object.entries(catalog.image)) {
    if (!keys[model]) throw Error(model);
    caps.keyField = keys[model];
}
for (const [name, cap] of Object.entries(catalog.video)) {
    cap.variants = cap.variants.filter(v => v.required.every(role => ['startFrame','endFrame','ref'].includes(role)));
    if (!cap.variants.length) delete catalog.video[name];
    delete cap.description;
    delete cap.refDurationLimits;
}
const file = path.join(root, 'creation_models.json');
const output = JSON.stringify(catalog, null, 2) + '\n';
if (process.argv.includes('--check')) {
    if (output !== fs.readFileSync(file, 'utf8').replaceAll('\r\n','\n')) throw Error('Stale creation models');
} else fs.writeFileSync(file, output);
