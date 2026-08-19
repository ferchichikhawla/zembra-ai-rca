import { Injectable, OnModuleInit, Logger } from '@nestjs/common';
import { App, SlackEventMiddlewareArgs } from '@slack/bolt';
import * as amqplib from 'amqplib';

@Injectable()
export class AppService implements OnModuleInit {
  private readonly logger = new Logger(AppService.name);
  private channel: amqplib.Channel;

  async onModuleInit(): Promise<void> {
    try {
      // Connexion RabbitMQ avec retry et timeout augmenté
      this.logger.log('Connecting to RabbitMQ...');
      const conn = await amqplib.connect(
        process.env.RABBITMQ_URL ?? 'amqp://admin:admin@localhost:5672',
        {
          timeout: 30000,
          heartbeat: 60,
        }
      );

      conn.on('error', (err) => {
        this.logger.error('RabbitMQ connection error:', err.message);
      });

      conn.on('close', () => {
        this.logger.warn('RabbitMQ connection closed');
      });

      this.channel = await conn.createChannel();
      await this.channel.assertQueue('alerts', { durable: true });
      this.logger.log('RabbitMQ connected — queue: alerts');
    } catch (error) {
      this.logger.error(` Failed to connect to RabbitMQ: ${error.message}`);
      this.logger.warn('Application will start without RabbitMQ. Messages will not be queued.');
      this.logger.warn('To fix: Start RabbitMQ with "docker-compose up rabbitmq"');
    }

    // Slack Socket Mode
    try {
      const app = new App({
        token: process.env.SLACK_BOT_TOKEN,
        appToken: process.env.SLACK_APP_TOKEN,
        socketMode: true,
      });

      app.message(async (args: SlackEventMiddlewareArgs<'message'>): Promise<void> => {
        const { message } = args;
        if ('text' in message && typeof message.text === 'string') {
          if (this.channel) {
            let cleanText = message.text
              .replace(/<([^|>]+)\|([^>]+)>/g, '$1')
              .replace(/<([^>]+)>/g, '$1');

            const payload = JSON.stringify({ text: cleanText, ts: message.ts });
            this.channel.sendToQueue('alerts', Buffer.from(payload), { persistent: true });
            this.logger.log(`Alert published to queue: ${cleanText.substring(0, 60)}...`);
          } else {
            this.logger.warn('Message received but RabbitMQ not available');
          }
        }
      });

      await app.start();
      this.logger.log(' Slack Socket Mode connected — waiting for alerts...');
    } catch (error) {
      this.logger.error(`Failed to start Slack Socket Mode: ${error.message}`);
      this.logger.warn('Check your SLACK_BOT_TOKEN and SLACK_APP_TOKEN in .env file');
    }
  }
}
