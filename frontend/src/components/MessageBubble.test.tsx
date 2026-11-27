// Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
// SPDX-License-Identifier: MIT-0

import React from 'react';
import { render, screen } from '@testing-library/react';
import { MessageBubble } from './MessageBubble';
import { Message } from '../types';

function bubble(text: string) {
  const message = { id: 'm1', kind: 'bot', text, verified: true } as unknown as Message;
  return render(<MessageBubble message={message} />);
}

test('an answer renders its Markdown: bold, paragraphs and lists', () => {
  const { container } = bubble(
    'Two visits:\n\n**First Visit (May 27, 2026):**\n- Height 52.6 cm\n- Weight 3.1 kg\n',
  );
  expect(screen.getByText('First Visit (May 27, 2026):').tagName).toBe('STRONG');
  expect(container.querySelectorAll('li')).toHaveLength(2);
  expect(screen.getByText('Height 52.6 cm').tagName).toBe('LI');
  expect(container.textContent).not.toContain('**');
});

test('raw HTML in an answer is not rendered', () => {
  const { container } = bubble('Hi <img src=x onerror="alert(1)"> <b>there</b>');
  expect(container.querySelector('img')).toBeNull();
  expect(container.querySelector('b')).toBeNull();
});

test('links open in a new tab without access to the page', () => {
  bubble('See [the record](https://example.com/r)');
  const link = screen.getByRole('link', { name: 'the record' });
  expect(link).toHaveAttribute('target', '_blank');
  expect(link).toHaveAttribute('rel', 'noopener noreferrer');
});
