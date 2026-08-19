import { Injectable, Logger } from '@nestjs/common';
import axios from 'axios';

export interface SlackMessage {
  ts: string;
  text?: string;
  user?: string;
  subtype?: string;
}

export interface ClassifiedAlert {
  ts: string;
  text: string;
  label: string;
  confidence: number;
  description: string;
  cleaned: string;
  exception: string;
  top3: { label: string; confidence: number }[];
}

interface SlackHistoryResponse {
  ok: boolean;
  messages?: SlackMessage[];
  response_metadata?: { next_cursor?: string };
  error?: string;
}

export interface SlackChannel {
  id: string;
  name: string;
  is_private: boolean;
}

interface SlackChannelsResponse {
  ok: boolean;
  channels?: SlackChannel[];
  response_metadata?: { next_cursor?: string };
  error?: string;
}

@Injectable()
export class SlackService {
  private readonly logger = new Logger(SlackService.name);
  private readonly slackApi = 'https://slack.com/api';
  private readonly classifierApi = process.env.CLASSIFIER_API_URL ?? 'http://localhost:8000';

  async classifyMessage(text: string): Promise<ClassifiedAlert | null> {
    try {
      const res = await axios.post(`${this.classifierApi}/classify`, { 
        message: text 
      }, {
        timeout: 5000, // 5 second timeout
      });
      return { ts: '', text, ...res.data } as ClassifiedAlert;
    } catch (e) {
      this.logger.error(`Classifier error: ${e.message}`);
      return null;
    }
  }

  async getAllChannels(): Promise<SlackChannel[]> {
    const channels: SlackChannel[] = [];
    let cursor: string | undefined;

    do {
      const res = await axios.get<SlackChannelsResponse>(
        `${this.slackApi}/conversations.list`,
        {
          headers: {
            Authorization: `Bearer ${process.env.SLACK_BOT_TOKEN}`,
          },
          params: {
            limit: 200,
            cursor,
            types: 'public_channel,private_channel',
          },
        },
      );

      if (!res.data.ok) {
        this.logger.error(res.data.error);
        throw new Error(res.data.error);
      }

      channels.push(...(res.data.channels ?? []));
      cursor = res.data.response_metadata?.next_cursor;
    } while (cursor);

    return channels;
  }

  async getAllMessagesFromChannel(channelId: string): Promise<SlackMessage[]> {
    const messages: SlackMessage[] = [];
    let cursor: string | undefined;

    do {
      const res = await axios.get<SlackHistoryResponse>(
        `${this.slackApi}/conversations.history`,
        {
          headers: {
            Authorization: `Bearer ${process.env.SLACK_BOT_TOKEN}`,
          },
          params: {
            channel: channelId,
            limit: 200,
            cursor,
          },
        },
      );

      if (!res.data.ok) {
        this.logger.error(res.data.error);
        throw new Error(res.data.error);
      }

      messages.push(...(res.data.messages ?? []));
      cursor = res.data.response_metadata?.next_cursor;
    } while (cursor);

    return messages;
  }
}
