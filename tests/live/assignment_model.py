"""Script two model responses over loopback; both Pi sessions and their tools are real."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import takewhile
import json
from pathlib import Path
from threading import Event, Thread


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        messages = payload['messages']
        last = messages[-1]
        text = json.dumps(last['content'])
        newest_inputs = list(takewhile(lambda msg: msg['role'] == 'user', reversed(messages)))
        if len(newest_inputs) >= 2 and all(prompt in str(newest_inputs) for prompt in
                                            ('My extra question', 'Report the checkout branch.')):
            self.server.mixed_input.set()
            delta, reason = {'content': 'Answer to both prompts.'}, 'stop'
        elif 'My extra question' in text:
            delta, reason = {'content': 'Answer to extra human question.'}, 'stop'
        elif last['role'] == 'tool' and last.get('tool_call_id') == 'branch-1':
            delta, reason = {'content': 'Worker reports branch ' + last['content'].strip() + '.'}, 'stop'
        elif last['role'] == 'tool':
            delta, reason = {'content': 'Received: ' + str(last['content'])}, 'stop'
        elif last['role'] == 'user' and 'Open Atlas' in text:
            tools = [tool['function']['name'] for tool in payload.get('tools', [])]
            if 'bernstein_open' in tools:
                call = {'index': 0, 'id': f'open-{len(messages)}', 'type': 'function', 'function': {
                    'name': 'bernstein_open', 'arguments': json.dumps({'project': 'Atlas'})}}
                delta, reason = {'tool_calls': [call]}, 'tool_calls'
            else:
                delta, reason = {'content': 'Open tool unavailable'}, 'stop'
        elif 'One more question' in text:
            self.server.overlap_started.set()
            self.server.release_overlap.wait(timeout=30)
            delta, reason = {'content': 'Reply to overlapping human input.'}, 'stop'
        elif 'human question' in text:
            self.server.human_started.set()
            self.server.release_human.wait(timeout=30)
            delta, reason = {'content': 'Reply only to the human question.'}, 'stop'
        elif any(prompt in text for prompt in ('Ask example for its branch.', 'Ask other now.', 'Ask other again.', 'Try other now.')):
            tools = [tool['function']['name'] for tool in payload.get('tools', [])]
            if 'bernstein_assign' not in tools:
                delta, reason = {'content': 'Assignment tool unavailable'}, 'stop'
            else:
                project = 'other' if 'other' in text else 'example'
                arguments = {'project': project, 'assignment': 'Report the checkout branch.'}
                call = {'index': 0, 'id': f'assignment-{len(messages)}', 'type': 'function', 'function': {
                    'name': 'bernstein_assign', 'arguments': json.dumps(arguments)}}
                delta, reason = {'tool_calls': [call]}, 'tool_calls'
        elif 'Report the checkout branch.' in text and 'Bernstein' in text:
            self.server.assignment_started.set()
            self.server.release_assignment.wait(timeout=30)
            call = {'index': 0, 'id': 'branch-1', 'type': 'function', 'function': {
                'name': 'bash', 'arguments': json.dumps({'command': 'git branch --show-current'})}}
            delta, reason = {'tool_calls': [call]}, 'tool_calls'
        else:
            delta, reason = {'content': 'Unexpected model input'}, 'stop'
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        for change, finish in [({'role': 'assistant'}, None), (delta, None), ({}, reason)]:
            event = {'id': 'fixture', 'object': 'chat.completion.chunk', 'model': 'fixture',
                     'choices': [{'index': 0, 'delta': change, 'finish_reason': finish}]}
            self.wfile.write(('data: ' + json.dumps(event) + '\n\n').encode())
        self.wfile.write(b'data: [DONE]\n\n')


def configure_model(test, *, follow_up_mode=None):
    server = ThreadingHTTPServer(('127.0.0.1', 0), Model)
    server.human_started, server.release_human = Event(), Event()
    server.mixed_input = Event()
    server.assignment_started, server.release_assignment = Event(), Event()
    server.overlap_started, server.release_overlap = Event(), Event()
    server.release_assignment.set()
    server.release_overlap.set()
    test.addCleanup(server.server_close)
    Thread(target=server.serve_forever, daemon=True).start()
    test.addCleanup(server.shutdown)
    agent = Path(test.env['PI_CODING_AGENT_DIR'])
    extensions = agent / 'extensions'
    extensions.mkdir(parents=True)
    (extensions / 'observer.ts').symlink_to(Path(__file__).with_name('assignment_observer.ts'))
    provider = {'baseUrl': f'http://127.0.0.1:{server.server_port}/v1', 'api': 'openai-completions',
                'apiKey': 'fixture', 'models': [{'id': 'fixture', 'name': 'Fixture'}]}
    (agent / 'models.json').write_text(json.dumps({'providers': {'fixture': provider}}))
    settings = {'defaultProvider': 'fixture', 'defaultModel': 'fixture'}
    if follow_up_mode:
        settings['followUpMode'] = follow_up_mode
        (agent / 'keybindings.json').write_text(json.dumps({'app.message.followUp': ['ctrl+g']}))
    (agent / 'settings.json').write_text(json.dumps(settings))
    test.addCleanup(server.release_human.set)
    test.addCleanup(server.release_assignment.set)
    test.addCleanup(server.release_overlap.set)
    return server
