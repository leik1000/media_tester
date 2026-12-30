import json
import sqlite3
from contextlib import closing
from unittest.mock import patch

import httpx
import app
import chat_backend as chat
from tests.test_chat_backend import ChatApiTestBase, _sse_events
from generation_tools import normalize


class CreationTests(ChatApiTestBase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        cfg = app.read_saved_config()['config']
        cfg.update(gptImage26SunburstApiKey='private-image', videoApiKeys={'kling-4-5':'private-video'})
        self.write_config(cfg)
        self.cid = chat.create_conversation(provider='deepseek', model='deepseek-flash')['id']
        self.root = f'/api/chat/conversations/{self.cid}'

    async def propose(self, name='generate_image', mode='confirm', **args):
        async def stream(provider, model, messages, *, proxy, tools):
            self.assertIn(name, [t['function']['name'] for t in tools])
            self.assertNotIn('private-image', json.dumps(messages))
            yield {'type':'tool', 'call':{'id':'call_1', 'type':'function', 'function':{
                'name':name, 'arguments':json.dumps({'prompt':'test prompt', **args})}}}
            yield {'type':'finish','reason':'tool_calls'}
        with patch.object(chat, 'stream_upstream_chat', stream):
            r = await self.client.post(self.root+'/messages', json={'content':'请生成作品'}, headers={'X-Creation-Mode':mode})
        events = _sse_events(r.text)
        self.assertEqual(events[-1]['type'], 'done', events)
        return next(e for e in events if e['type']=='creation')

    async def test_gallery_reference_reuses_preview_and_original(self):
        from io import BytesIO
        from PIL import Image
        thumb = BytesIO()
        Image.new('RGB', (270,480)).save(thumb, 'WEBP')
        thumb.seek(0)
        task = dict(id='asset', status='completed', type='image', url='https://example.org/original.png',
                    thumbnailUrl='https://example.org/thumb.webp', thumbnail_object_key='thumb.webp')
        chat.gallery_preview_bytes.cache_clear()
        self.addCleanup(chat.gallery_preview_bytes.cache_clear)
        fake, calls = self.fake_stream(['ok'])
        with patch.object(app.creations, 'task', return_value=task), patch.object(chat, 'stream_upstream_chat', fake), \
                patch.object(chat.r2, 'open_object', return_value={'Body':thumb}) as read:
            for body in [{'gallery_task_ids':['asset']}, {'content':'continue'}]:
                r = await self.client.post(self.root+'/messages', json=body)
                self.assertEqual(_sse_events(r.text)[-1]['type'], 'done', r.text)
            read.assert_called_once_with('thumb.webp')
            self.assertIn('data:image/jpeg;base64,', str(calls))
        asset = app.creations.history(self.cid)[1]['图1']
        self.assertEqual(app.creations.resolve(asset),task['url'])
        self.assertFalse(chat.attachment_file_path(asset['attachment']).exists())
        with patch.object(app.creations,'task',return_value=None):
            r = await self.client.post(self.root+'/messages',json={'gallery_task_ids':['bad']})
            self.assertEqual(r.status_code,400)

    async def test_serial_parallel_and_excess_calls_share_message_limit(self):
        for content, groups, expected in [('生成5张不同风格的动漫人物',[1,1,1,1,1],5),
                                           ('生成五张插画',[5],5), ('生成12张海报',[3,9],10),
                                           ('生成三张风景',[8],3), ('生成一组图片',[15],10)]:
            with self.subTest(content=content):
                remaining = iter(groups)
                prompts = []
                async def stream(provider, model, history, **kwargs):
                    if prompts:
                        self.assertEqual(history[-1]['role'], 'tool')
                        self.assertEqual(json.loads(history[-1]['content'])['remaining'],expected-len(prompts))
                    for _ in range(next(remaining)):
                        prompt = f'style {len(prompts)}'
                        prompts.append(prompt)
                        yield {'type':'tool','call':{'id':str(len(prompts)), 'type':'function', 'function':{
                            'name':'generate_image','arguments':json.dumps({'prompt':prompt})}}}
                    yield {'type':'finish','reason':'tool_calls'}
                with patch.object(chat,'stream_upstream_chat',stream):
                    r = await self.client.post(self.root+'/messages',json={'content':content},headers={'X-Creation-Mode':'auto'})
                events = _sse_events(r.text)
                self.assertEqual(events[-1]['type'],'done',events)
                ids = [e['id'] for e in events if e['type']=='creation' and e['auto']]
                self.assertEqual(len(set(ids)),expected)
                cards = [c for c in app.creations.history(self.cid)[0] if c['id'] in ids]
                self.assertEqual([c['params']['prompt'] for c in cards],prompts[:expected])
                self.assertEqual(len({c['batch'] for c in cards}),1)

    async def test_migration_preserves_old_card_and_rejects_eleventh_slot(self):
        with closing(sqlite3.connect(chat.CHAT_DB_PATH)) as db, db:
            db.execute('DROP TABLE chat_creations')
            db.execute('CREATE TABLE chat_creations(id TEXT PRIMARY KEY,conversation_id TEXT,message_id INTEGER UNIQUE,kind TEXT,params TEXT,task_id TEXT UNIQUE,claimed_at REAL)')
            db.execute("INSERT INTO chat_creations VALUES('old',?,1,'image','{}','task',42)",(self.cid,))
        chat.init_chat_db()
        chat.init_chat_db()
        with closing(sqlite3.connect(chat.CHAT_DB_PATH)) as db, db:
            self.assertEqual(db.execute('SELECT id,task_id,slot FROM chat_creations').fetchone(), ('old','task',1))
            sql = "INSERT INTO chat_creations(id,conversation_id,message_id,kind,params,slot) VALUES('new',?,1,'image','{}',?)"
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(sql,(self.cid,11))
            db.execute(sql,(self.cid,2))

    async def test_confirm_once_then_reuse_original_as_video_frame(self):
        proposal = await self.propose(aspect_ratio='9:16', image_size='2K')
        self.assertFalse(proposal['auto'])
        url = self.root+'/creations/'+proposal['id']
        listing = (await self.client.get(self.root+'/creations')).json()
        self.assertEqual(listing['cards'][0]['status'], 'draft')
        self.assertNotIn('private-image', json.dumps(listing))
        other = chat.create_conversation()['id']
        self.assertEqual((await self.client.post(url.replace(self.cid,other), json={})).status_code,404)
        with patch.object(app,'run_image_task') as worker:
            bad = await self.client.post(url,json={'params':{'prompt':'x','references':['https://bad.invalid']}})
            self.assertEqual(bad.status_code,400)
            first = await self.client.post(url,json={})
            again = await self.client.post(url,json={})
            self.assertEqual(first.json(),again.json())
            worker.assert_called_once()
            tid, fields = worker.call_args.args
            self.assertEqual(fields['api_key'],'private-image')
            self.assertEqual(fields['aspect_ratio'],'9:16')
        original = 'https://media.example.org/original.png'
        app.db_update_task(tid,status='completed',local_url=original,thumbnail_url='thumb.webp')
        app.tasks_store.pop(tid,None)
        video = await self.propose('generate_video', 'auto', references=['图1'], duration=5, frames=True)
        self.assertTrue(video['auto'])
        with patch.object(app,'run_video_task') as worker, patch.object(app,'prepare_reference_urls',side_effect=lambda urls,*_:urls):
            result = await self.client.post(self.root+'/creations/'+video['id'],json={})
            self.assertEqual(result.status_code,200,result.text)
            worker.assert_called_once()
            vid, fields = worker.call_args.args
            self.assertEqual((fields['start_frame'],fields['variant'],fields['duration']), (original,'i2v',5))
            app.tasks_store.pop(vid,None)
        chat.delete_conversation(self.cid)
        self.assertFalse(app.creations.history(self.cid)[0])
        self.assertEqual(app.db_get_task(tid)['url'],original)

    async def test_text_only_request_has_no_tools_even_in_auto(self):
        fake, calls = self.fake_stream(['prompt'])
        with patch.object(chat, 'stream_upstream_chat', fake):
            response = await self.client.post(self.root+'/messages', headers={'X-Creation-Mode':'auto'},
                                              json={'content':'先给我方案，暂时不要生成图片'})
        self.assertEqual(_sse_events(response.text)[-1]['type'], 'done')
        self.assertEqual(len(calls), 1)
        self.assertFalse(app.creations.history(self.cid)[0])

    async def test_image_defaults_and_explicit_overrides(self):
        root = app.read_saved_config()
        root['config'].update(gptImage2ApiKey='other', creation={'image_size':'1K','aspect_ratio':'1:1'})
        root['image'] = {'model':'gpt-image-2'}
        app.write_saved_config(root)
        for prompt, subject, expected in [('海边写真',None,'9:16'), ('山水风景',None,'16:9'),
                                          ('人物写真海报','poster','16:9'), ('studio shot','portrait','9:16')]:
            await self.propose(prompt=prompt, subject=subject)
            p = app.creations.history(self.cid)[0][-1]['params']
            self.assertEqual((p['model'],p['image_size'],p['aspect_ratio']), ('gpt-image-2.6-sunburst','2K',expected))
        await self.propose(subject='portrait',model='gpt-image-2',image_size='4K',aspect_ratio='1:1')
        p = app.creations.history(self.cid)[0][-1]['params']
        self.assertEqual((p['model'],p['image_size'],p['aspect_ratio']), ('gpt-image-2','4K','1:1'))

    async def test_video_options_and_reference_limits(self):
        available = app.creations.preferences()[1]
        for n in (0,1,2,3):
            refs = [f'图{i}' for i in range(n)]
            args = dict(prompt='hi',references=refs)
            if n == 3:
                with self.assertRaises(ValueError):
                    normalize('video',args,refs,available,{})
            else:
                p = normalize('video',args,refs,available,{})
                self.assertEqual(p['variant'], 'i2v' if n else 't2v')
        with self.assertRaises(ValueError):
            normalize('video',dict(prompt='hi',duration=999),[],available,{})

    async def test_streamed_arguments_and_followup_tool_result(self):
        sent = []
        def handler(request):
            sent.append(json.loads(request.content))
            name, params = ('get_model_capabilities', {'model':'kling-4-5'}) if len(sent)==1 else ('generate_video', {'prompt':'waves'})
            raw = json.dumps(params)
            parts = [{'index':0,'id':'c1','type':'function','function':{'name':name,'arguments':raw[:4]}},
                     {'index':0,'function':{'arguments':raw[4:]}}]
            chunks = [{'choices':[{'delta':{'tool_calls':[part]}}]} for part in parts]
            chunks.append({'choices':[{'delta':{},'finish_reason':'tool_calls'}]})
            return httpx.Response(200,headers={'Content-Type':'text/event-stream'},text=''.join('data: '+json.dumps(x)+'\n\n' for x in chunks))
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        with patch.object(chat.httpx,'AsyncClient',side_effect=[client,httpx.AsyncClient(transport=httpx.MockTransport(handler))]):
            response = await self.client.post(self.root+'/messages',headers={'X-Creation-Mode':'confirm'},json={'content':'生成视频'})
        self.assertIn('creation',[e['type'] for e in _sse_events(response.text)], response.text)
        self.assertEqual(sent[1]['messages'][-1]['tool_call_id'],'c1')
        self.assertEqual(sent[1]['messages'][-1]['role'],'tool')
        self.assertNotIn('private-video',json.dumps(sent))
