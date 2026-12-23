// Elcy AI chat: sends questions to Flask and shows the answers without reloading the page

// Page elements the chat uses
const chatMessages = document.getElementById('ai-chat-messages');
const chatForm = document.getElementById('ai-chat-form');
const chatInput = document.getElementById('ai-chat-input');
const sendButton = document.getElementById('ai-chat-send');
const clearButton = document.getElementById('ai-chat-clear');
const suggestions = document.getElementById('ai-chat-suggestions');
const chipButtons = document.querySelectorAll('.chat-chip');

// Scroll the conversation to the newest message
function scrollToBottom() {
    chatMessages.scrollTop = chatMessages.scrollHeight;
}

// Add one chat bubble to the panel and scroll down to it
function addBubble(role, text) {
    const bubble = document.createElement('p');
    bubble.className = 'chat-bubble chat-log ' + (role === 'user' ? 'chat-bubble-user' : 'chat-bubble-ai');
    // textContent shows the answer as plain text, so it can't add HTML to the page
    bubble.textContent = text;
    chatMessages.appendChild(bubble);
    scrollToBottom();
    return bubble;
}

// Send a question to Flask, show "Thinking...", then replace it with the answer
async function sendQuestion(question) {
    question = question.trim();
    if (!question) {
        return;
    }
    // Hide the suggestions once the conversation starts
    suggestions.hidden = true;
    addBubble('user', question);
    chatInput.value = '';
    sendButton.disabled = true;
    const answerBubble = addBubble('ai', 'Thinking...');
    answerBubble.classList.add('chat-thinking');

    try {
        const response = await fetch('/admin/ai-chat', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({question: question})
        });
        const data = await response.json();
        answerBubble.textContent = data.reply;
    } catch (error) {
        // Network error, or a non-JSON reply such as the Access Denied page
        answerBubble.textContent = 'Sorry, something went wrong. Please refresh the page and try again.';
    }

    answerBubble.classList.remove('chat-thinking');
    sendButton.disabled = false;
    scrollToBottom();
    chatInput.focus();
}

// Send the typed question (the browser checks required and maxlength first)
chatForm.addEventListener('submit', function (event) {
    event.preventDefault();
    sendQuestion(chatInput.value);
});

// Send a suggested question when its chip is clicked
chipButtons.forEach(function (chip) {
    chip.addEventListener('click', function () {
        sendQuestion(chip.textContent);
    });
});

// Clear the conversation in Flask's session, then remove the bubbles from the panel
clearButton.addEventListener('click', async function () {
    await fetch('/admin/ai-chat/clear', {method: 'POST'});
    document.querySelectorAll('.chat-log').forEach(function (bubble) {
        bubble.remove();
    });
    // Show the suggestions again for the fresh conversation
    suggestions.hidden = false;
});

// Show the newest saved message when the panel opens
document.getElementById('ai-chat').addEventListener('toggle', scrollToBottom);
