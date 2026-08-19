import {
  Controller,
  Get,
  Post,
  Body,
  Param,
  HttpCode,
  HttpException,
  HttpStatus,
} from '@nestjs/common';
import { SlackService, ClassifiedAlert } from './slack.service';

/* ========= TYPES ========= */

interface SlackEventBody {
  type: string;
  challenge?: string;
  [key: string]: any;
}

/* ========= CONTROLLER ========= */

@Controller('slack')
export class AppController {
  constructor(private readonly slackService: SlackService) {}

  /* 🔹 Webhook Slack (Socket Mode / Events API) */
  @Post('events')
  @HttpCode(200)
  handleSlackEvents(@Body() body: SlackEventBody) {
    if (body.type === 'url_verification') {
      return { challenge: body.challenge };
    }

    console.log('Slack event reçu:', body);
    return { ok: true };
  }

  /* 🔹 Lister TOUS les channels */
  @Get('channels')
  async listChannels() {
    const channels = await this.slackService.getAllChannels();

    return {
      success: true,
      count: channels.length,
      data: channels.map((c) => ({
        id: c.id,
        name: c.name,
        isPrivate: c.is_private,
      })),
    };
  }

  @Get('channel/:channelId/messages')
  async getMessagesByChannelId(@Param('channelId') channelId: string) {
    if (!channelId) {
      throw new HttpException('channelId is required', HttpStatus.BAD_REQUEST);
    }

    const messages =
      await this.slackService.getAllMessagesFromChannel(channelId);

    return {
      success: true,
      channelId,
      count: messages.length,
      data: messages,
    };
  }

  @Get('channel/:channelId/classify')
  async classifyChannel(@Param('channelId') channelId: string) {
    if (!channelId) {
      throw new HttpException('channelId is required', HttpStatus.BAD_REQUEST);
    }

    const messages = await this.slackService.getAllMessagesFromChannel(channelId);
    const results: ClassifiedAlert[] = [];

    for (const msg of messages) {
      if (!msg.text || msg.subtype) continue;
      const classified = await this.slackService.classifyMessage(msg.text);
      if (classified) {
        results.push({ ...classified, ts: msg.ts });
      }
    }

    return {
      success: true,
      channelId,
      count: results.length,
      data: results,
    };
  }
}
