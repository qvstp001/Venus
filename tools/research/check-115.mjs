import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import { test } from 'node:test';

// Resolve only the three project-specific imports used in this test.
// Use the checked-out modules directly, without building or starting the apps.
const root = new URL('../../.tooling/references/', import.meta.url);
const monkey = '115master/apps/monkey/src/';
const media = monkey + 'utils/mediaIndex/';
const subs = '115-plus-desktop/src/utils/subtitles/';
const source = path => new URL(path, root);
const aliases = new Map([
  ['./protectedFolders', media + 'protectedFolders.ts'],
  ['@/utils/mediaIndex/cinemaTitleParser', media + 'cinemaTitleParser.ts'],
  ['./detect', subs + 'detect.ts'],
]);
const hooks = registerHooks({
  resolve(specifier, context, next) {
    const file = aliases.get(specifier);
    return next(file ? source(file).href : specifier, context);
  },
});
const { parseCinemaTitle } = await import(source(media + 'cinemaTitleParser.ts'));
const { sortAndGroupEpisodeFiles } = await import(source(monkey + 'pages/library/components/detail/episodeGrouping.ts'));
const { srtToVtt } = await import(source('115master/packages/utils/src/subtitle/index.ts'));
const { parseTextSubtitle } = await import(source(subs + 'textParser.ts'));
hooks.deregister();

const { default: classify } = await import(source('115-yingshiku/lib/classify.js'));
const { default: quality } = await import(source('115-yingshiku/lib/quality.js'));
const { default: hls } = await import(source('115-yingshiku/lib/hls-direct.js'));

test('电影名称、年份和画质分开提取', () => {
  const file = '星河.2024.2160p.HDR.mkv';
  const movie = parseCinemaTitle(file);
  assert.equal(movie.title, '星河');
  assert.equal(movie.year, 2024);
  assert.equal(movie.mediaType, 'movie');
  assert.equal(classify.parse(file).resolution, '4K');
  assert.equal(quality.best(['星河.1080p.mkv', file]).name, file);
});

test('只有集数的文件从目录提取片名', () => {
  const result = parseCinemaTitle('03.mkv', '晨光');
  assert.equal(result.title, '晨光');
  assert.equal(result.episode, 3);
});

test('季集排序保留原始文件 ID', () => {
  const files = ['S02E01', 'S01E10', 'S01E02'].map((tag, n) => ({
    name: '晨光.' + tag + '.1080p.mkv', fid: '900719925474099' + (n + 3),
    cid: '42', pickCode: 'demo' + n, size: 4096, duration: 1200, mtime: 0,
  }));
  const result = sortAndGroupEpisodeFiles(files);
  assert.deepEqual(result.groups.map(g => g.season), [1, 2]);
  assert.deepEqual(result.orderedFiles.map(f => f.fid), [files[2].fid, files[1].fid, files[0].fid]);
});

test('分类生成的名称不能用作单集唯一键', () => {
  const name = tag => classify.buildName(classify.parse('晨光.S01' + tag + '.1080p.mkv'));
  assert.equal(name('E01'), name('E02'));
});

const subtitle = { sid: '1', language: 'zh', title: '测试', url: '', type: 'srt' };
test('两套字幕工具处理同一份带 BOM 和 CRLF 的双语字幕', async () => {
  const srt = '\uFEFF1\r\n00:00:01,500 --> 00:00:03,250\r\n<i>早安</i>\r\nMorning\r\n';
  const vtt = srtToVtt(srt);
  assert.ok(vtt.startsWith('WEBVTT\n\n'));
  for (const text of [srt, vtt]) {
    const result = await parseTextSubtitle(subtitle, text);
    assert.equal(result.type, text === srt ? 'srt' : 'vtt');
    assert.deepEqual(result.cues, [{ start: 1.5, end: 3.25, text: '早安\nMorning' }]);
  }
});

test('ASS 需要独立渲染路径', async () => {
  await assert.rejects(parseTextSubtitle(subtitle, '[Script Info]\nTitle: demo'), /ASS/);
});

test('HLS 低清选档、相对路径和缺失音轨组', () => {
  const list = [
    '#EXTM3U',
    '#EXT-X-STREAM-INF:BANDWIDTH=1000000,RESOLUTION=1280x720,AUDIO="missing"',
    '720.m3u8',
    '#EXT-X-STREAM-INF:BANDWIDTH=7500000,RESOLUTION=3840x2160',
    '2160.m3u8',
  ].join('\n');
  const output = hls.directList(list, 'https://video.invalid/demo/master.m3u8', 'low');
  assert.ok(output.includes('https://video.invalid/demo/720.m3u8'));
  assert.doesNotMatch(output, /2160|missing/);
});
