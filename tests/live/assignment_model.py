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
        elif ((last['role'] == 'user' and 'Audit Atlas diagnostics' in text) or
              (last['role'] == 'tool' and last.get('tool_call_id', '').startswith('audit-first-'))):
            # Repeat the tool call with a new call ID after its first result, within the same human request.
            stage = 'first' if last['role'] == 'user' else 'replay'
            if stage == 'first':
                self.server.audit_long_reply = 'again' not in text
                self.server.audit_alias = 'via alias' in text
                self.server.cross_route = 'in background' in text
            else:
                self.server.audit_first_result = str(last['content'])
            arguments = {'project': 'Atlas', 'worktree': 'draft', 'assignment': 'Check the diagnostics.'}
            if self.server.audit_alias:
                arguments = {'project': 'Atlas' if stage == 'first' else self.server.atlas_path,
                             'newTask': 'audit-diagnostics' if stage == 'first' else 'inspect-diagnostics',
                             'assignment': 'Check the diagnostics.'}
            name = 'bernstein_open'
            if self.server.cross_route:
                arguments = {'project': 'Atlas', 'assignment': 'Check the diagnostics.'}
                if stage == 'first':
                    name = 'bernstein_assign'
                else:
                    arguments['newTask'] = 'retry-diagnostics'
            call = {'index': 0, 'id': f'audit-{stage}-{len(messages)}', 'type': 'function', 'function': {
                'name': name, 'arguments': json.dumps(arguments)}}
            delta, reason = {'tool_calls': [call]}, 'tool_calls'
        elif last['role'] == 'user' and 'Assignment from Bernstein' in text and 'Check the diagnostics.' in text:
            # First audit executes but has no usable reply. A later explicit attempt succeeds.
            reply = 'X' * (49 * 1024) if self.server.audit_long_reply else 'Diagnostics checked.'
            delta, reason = {'content': reply}, 'stop'
        elif (last['role'] == 'tool' and last.get('tool_call_id', '').startswith('audit-replay-')
              and not str(last['content']).startswith('Compare existing worktrees:')):
            delta, reason = {'content': f"First: {self.server.audit_first_result}; replay: {last['content']}"}, 'stop'
        elif last['role'] == 'tool' and last.get('tool_call_id') == 'branch-1':
            delta, reason = {'content': 'Worker reports branch ' + last['content'].strip() + '.'}, 'stop'
        elif last['role'] == 'tool' and str(last['content']).startswith('Compare existing worktrees:'):
            plan = json.loads(last['content'].split(': ', 1)[1])
            related = [task for task in plan['tasks'] if task == 'coordinator-diagnostics']
            call = {'index': 0, 'id': f'route-{len(messages)}', 'type': 'function', 'function': {
                'name': 'bernstein_route', 'arguments': json.dumps({'request': plan['request'], 'related': related})}}
            delta, reason = {'tool_calls': [call]}, 'tool_calls'
        elif last['role'] == 'tool':
            delta, reason = {'content': 'Received: ' + str(last['content'])}, 'stop'
        elif 'Investigate ERR_DEMO from the original prompt' in text and 'Assignment from Bernstein' in text:
            delta, reason = {'content': 'I received ERR_DEMO in the checkout.'}, 'stop'
        elif last['role'] == 'user' and 'draft via Atlas path' in text:
            args = {'project': self.server.atlas_path, 'worktree': 'draft'}
            if 'Resume draft' in text:
                args['resume'] = True
            elif 'Investigate draft' in text:
                args['assignment'] = 'Investigate ERR_DEMO from the original prompt'
            call = {'index': 0, 'id': f'path-draft-{len(messages)}', 'type': 'function', 'function': {
                'name': 'bernstein_open', 'arguments': json.dumps(args)}}
            delta, reason = {'tool_calls': [call]}, 'tool_calls'
        elif last['role'] == 'user' and 'Check draft startup' in text:
            call = {'index': 0, 'id': 'draft-startup', 'type': 'function', 'function': {
                'name': 'bernstein_open', 'arguments': json.dumps({'project': 'Atlas', 'worktree': 'draft',
                    'assignment': 'Investigate ERR_DEMO from the original prompt'})}}
            delta, reason = {'tool_calls': [call]}, 'tool_calls'
        elif last['role'] == 'user' and 'Resume Atlas' in text:
            call = {'index': 0, 'id': 'resume-atlas', 'type': 'function', 'function': {
                'name': 'bernstein_open', 'arguments': json.dumps({'project': 'Atlas', 'resume': True})}}
            delta, reason = {'tool_calls': [call]}, 'tool_calls'
        elif last['role'] == 'user' and 'Fire up Atlas' in text:
            arguments = {'project': self.server.atlas_path if 'by path' in text else 'Atlas',
                         'newTask': 'draft' if 'as draft' in text else 'investigate-prompt-errors',
                         'assignment': 'Investigate ERR_DEMO from the original prompt'}
            if 'explicit linked checkout' in text:
                arguments['project'] = self.server.atlas_path + '-linked'
            call = {'index': 0, 'id': 'open-work', 'type': 'function', 'function': {
                'name': 'bernstein_open', 'arguments': json.dumps(arguments)}}
            delta, reason = {'tool_calls': [call]}, 'tool_calls'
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
        elif any(prompt in text for prompt in ('Ask example for its branch.', 'Ask Atlas for its branch.', 'Ask other now.', 'Ask other again.', 'Try other now.')):
            tools = [tool['function']['name'] for tool in payload.get('tools', [])]
            if 'bernstein_assign' not in tools:
                delta, reason = {'content': 'Assignment tool unavailable'}, 'stop'
            else:
                project = 'Atlas' if 'Ask Atlas' in text else 'other' if 'other' in text else 'example'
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
    server.atlas_path = str(Path(test.env['HOME']) / 'Projects/Atlas')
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
